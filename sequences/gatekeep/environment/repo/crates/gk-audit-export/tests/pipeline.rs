//! Passes end to end, from an in-memory audit trail to file sinks and to an HTTP relay on
//! loopback: ADR 0013's promises (each tenant gets its own entries, in id order, at least once; an
//! id that is not yet committed holds the line; a failing destination waits without holding up the
//! others) and the shipped shape (no `internal`).
use axum::extract::State;
use axum::http::{HeaderMap, StatusCode};
use axum::routing::post;
use axum::Router;
use gk_audit_export::cursor::Store;
use gk_audit_export::destinations::{self, Destination, Start};
use gk_audit_export::entry::Entry;
use gk_audit_export::run::{Exporter, Settings};
use gk_audit_export::sink::Sink;
use gk_audit_export::source::Memory;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

fn entry(id: i64, tenant: &str, kind: &str) -> Entry {
    Entry::from_columns(
        id,
        kind.into(),
        tenant.into(),
        "2026-02-24T10:00:00Z".into(),
        format!("gk-{}", id),
        format!("{} entry {}", kind, id),
        r#"{"limiter":"admin_window","route":"admin","tier":"admin","decision":"refuse","retry_after_s":2}"#,
    )
}

fn scratch(name: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("gk-audit-export-{}-{}", name, std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    std::fs::create_dir_all(&d).unwrap();
    d
}

fn settings() -> Settings {
    Settings { batch: 2, grace: Duration::from_secs(30), max_backoff: Duration::from_secs(60) }
}

fn file_dest(dir: &Path, tenant: &str) -> (Destination, Sink) {
    let mut d = destinations::workstation(dir, &[tenant.to_string()]).remove(0);
    d.start = Start::Oldest;
    let s = Sink::open(&d, Duration::from_secs(2)).unwrap();
    (d, s)
}

fn shipped_ids(dir: &Path, tenant: &str) -> Vec<i64> {
    let text = std::fs::read_to_string(dir.join(format!("{}.jsonl", tenant))).unwrap_or_default();
    text.lines().map(|l| serde_json::from_str::<serde_json::Value>(l).unwrap()["id"].as_i64().unwrap()).collect()
}

#[tokio::test]
async fn each_tenant_gets_its_own_entries_in_order() {
    let dir = scratch("own");
    let mem = Memory::default();
    for (id, t) in [(1, "t-acme"), (2, "t-birch"), (3, "t-acme"), (4, "t-acme"), (5, "t-birch"), (6, "t-acme")] {
        mem.push(entry(id, t, "limit"));
    }
    let store = Store::open(&dir.join("state")).unwrap();
    let mut x = Exporter::start(mem, store, vec![file_dest(&dir, "t-acme"), file_dest(&dir, "t-birch")], settings()).await.unwrap();
    let r = x.pass(Instant::now()).await.unwrap();
    assert!(r.caught_up, "{:?}", r);
    assert_eq!(r.delivered, 6);
    assert_eq!(shipped_ids(&dir, "t-acme"), vec![1, 3, 4, 6]);
    assert_eq!(shipped_ids(&dir, "t-birch"), vec![2, 5]);
    let _ = std::fs::remove_dir_all(&dir);
}

#[tokio::test]
async fn an_uncommitted_id_holds_the_line_until_it_commits() {
    let dir = scratch("gap");
    let mem = Memory::default();
    for id in 1..=4 {
        mem.push(entry(id, "t-acme", "limit"));
    }
    mem.uncommitted.lock().unwrap().insert(2);
    let store = Store::open(&dir.join("state")).unwrap();
    let mut x = Exporter::start(mem, store, vec![file_dest(&dir, "t-acme")], settings()).await.unwrap();
    let t = Instant::now();
    let r = x.pass(t).await.unwrap();
    assert!(!r.caught_up);
    assert_eq!(shipped_ids(&dir, "t-acme"), vec![1]);
    x.source.uncommitted.lock().unwrap().clear();
    x.pass(t + Duration::from_millis(200)).await.unwrap();
    assert_eq!(shipped_ids(&dir, "t-acme"), vec![1, 2, 3, 4]);
    let _ = std::fs::remove_dir_all(&dir);
}

/// A relay on loopback: answers each POST with the next scripted status (200 when the script is
/// used up) and keeps what it received.
#[derive(Clone, Default)]
struct Relay {
    script: Arc<Mutex<Vec<u16>>>,
    got: Arc<Mutex<Vec<(HeaderMap, String)>>>,
}

async fn receive(State(r): State<Relay>, headers: HeaderMap, body: String) -> StatusCode {
    let status = {
        let mut s = r.script.lock().unwrap();
        if s.is_empty() { 200 } else { s.remove(0) }
    };
    r.got.lock().unwrap().push((headers, body));
    StatusCode::from_u16(status).unwrap()
}

async fn relay(script: Vec<u16>) -> (String, Relay) {
    let r = Relay { script: Arc::new(Mutex::new(script)), got: Arc::default() };
    let app = Router::new().route("/ingest", post(receive)).with_state(r.clone());
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(async move {
        let _ = axum::serve(listener, app).await;
    });
    (format!("http://{}/ingest", addr), r)
}

fn http_dest(dir: &Path, url: &str, kinds: &[&str]) -> (Destination, Sink) {
    let text = format!(
        "[[destination]]\nname = \"acme-relay\"\ntenant = \"t-acme\"\nsink = \"http\"\nurl = \"{}\"\nstart = \"oldest\"\nkinds = [{}]\n",
        url,
        kinds.iter().map(|k| format!("\"{}\"", k)).collect::<Vec<_>>().join(", ")
    );
    let d = destinations::parse(&text, dir, "test").unwrap().remove(0);
    let s = Sink::open(&d, Duration::from_secs(2)).unwrap();
    (d, s)
}

#[tokio::test]
async fn the_relay_gets_batches_and_failures_are_retried() {
    let dir = scratch("relay");
    let (url, relay) = relay(vec![503]).await;
    let mem = Memory::default();
    for id in 1..=3 {
        mem.push(entry(id, "t-acme", "limit"));
    }
    mem.push(entry(4, "t-acme", "upstream_failure"));
    let mut x = Exporter::start(mem, Store::open(&dir.join("state")).unwrap(), vec![http_dest(&dir, &url, &["limit"])], settings()).await.unwrap();
    let t = Instant::now();
    let r = x.pass(t).await.unwrap();
    assert_eq!((r.delivered, r.failing), (0, 1));
    assert_eq!(x.dests[0].cursor, 0);
    // Within the backoff nothing is sent.
    x.pass(t + Duration::from_millis(500)).await.unwrap();
    assert_eq!(relay.got.lock().unwrap().len(), 1);
    let r = x.pass(t + Duration::from_secs(2)).await.unwrap();
    assert!(r.caught_up, "{:?}", r);
    assert_eq!(r.delivered, 3);
    let got = relay.got.lock().unwrap();
    // The failed batch, then two batches of two (batch = 2): 1-2, then 3 (4 is a kind the
    // destination does not take, read and passed over with it).
    assert_eq!(got.len(), 3);
    for (headers, body) in got.iter() {
        assert_eq!(headers.get("x-gk-tenant").unwrap(), "t-acme");
        assert!(!body.contains("internal"));
    }
    assert_eq!(got[1].0.get("x-gk-batch").unwrap(), "1-2");
    assert_eq!(got[2].0.get("x-gk-batch").unwrap(), "3-3");
    let last: serde_json::Value = serde_json::from_str(&got[2].1).unwrap();
    assert_eq!(last["entries"].as_array().unwrap().len(), 1);
    assert_eq!(x.dests[0].cursor, 4);
    let _ = std::fs::remove_dir_all(&dir);
}

#[tokio::test]
async fn a_rejection_keeps_the_cursor_and_does_not_hold_up_others() {
    let dir = scratch("reject");
    let (url, _relay) = relay(vec![401, 401, 401]).await;
    let mem = Memory::default();
    mem.push(entry(1, "t-acme", "limit"));
    mem.push(entry(2, "t-birch", "limit"));
    let dests = vec![http_dest(&dir, &url, &[]), file_dest(&dir, "t-birch")];
    let mut x = Exporter::start(mem, Store::open(&dir.join("state")).unwrap(), dests, settings()).await.unwrap();
    let r = x.pass(Instant::now()).await.unwrap();
    assert_eq!(r.failing, 1);
    assert_eq!(x.dests[0].cursor, 0);
    assert!(x.dests[0].last_error.as_deref().unwrap().starts_with("rejected"));
    assert_eq!(shipped_ids(&dir, "t-birch"), vec![2]);
    let status: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(dir.join("state/status.json")).unwrap()).unwrap();
    assert_eq!(status["destinations"][0]["failures"], 1);
    let _ = std::fs::remove_dir_all(&dir);
}
