//! gk-devupstream: imitations of the six upstream services, for development only (docs/
//! architecture.md describes the real ones). `gatectl up` starts it beside the gateway.
//!
//!   orders-svc 127.0.0.1:9001   ledger-svc 9002   files-svc 9003
//!   admin-svc  9004 (the tenant's audit view)   reports-svc 9005 (legacy reports)   sync-svc 9006
//!
//! Like the real services (and most application servers), each percent-decodes the request path
//! and resolves dot segments before it routes. Every service echoes what it received as JSON,
//! except admin-svc's audit view (`GET /t/{tenant}/admin/audit`: the tenant's entries of
//! audit.events, newest first, with `at`, `kind`, `correlation_id` and `detail`, never `internal`)
//! and reports-svc's legacy paths (`/legacy/...`: the tenant comes from the `tenant` query
//! parameter, 400 without it).
//!
//! Test switches in the query: `gk_status=<code>`, `gk_delay_ms=<ms>`, `gk_stream_kb=<n>` (a body
//! of n KiB, in 1 KiB chunks), `gk_hold=<tag>` (no response until the tag is released) and
//! `gk_hold_body=<tag>` (headers and a first chunk, the rest after the release). Release with
//! `POST http://127.0.0.1:9009/release?tag=<tag>` (header `X-GK-Control` when
//! GK_UPSTREAM_CONTROL_TOKEN is set). GK_UPSTREAM_LOG names a file that gets one JSON line per
//! request received, before it is answered.
use axum::body::{Body, Bytes};
use axum::extract::State;
use axum::http::{HeaderMap, Request, StatusCode};
use axum::response::{IntoResponse, Response};
use axum::{Json, Router};
use futures_util::stream;
use percent_encoding::percent_decode_str;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::Write;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};
use tokio::sync::watch;

const SERVICES: [(&str, u16); 6] =
    [("orders-svc", 9001), ("ledger-svc", 9002), ("files-svc", 9003), ("admin-svc", 9004), ("reports-svc", 9005), ("sync-svc", 9006)];

#[derive(Clone)]
struct Svc {
    name: &'static str,
}

static SEQ: AtomicU64 = AtomicU64::new(0);
static STARTED: OnceLock<Instant> = OnceLock::new();
static LOG: OnceLock<Option<Mutex<std::fs::File>>> = OnceLock::new();
static HOLDS: OnceLock<Mutex<HashMap<String, (watch::Sender<bool>, usize)>>> = OnceLock::new();

fn holds() -> &'static Mutex<HashMap<String, (watch::Sender<bool>, usize)>> {
    HOLDS.get_or_init(|| Mutex::new(HashMap::new()))
}

fn log_line(entry: &Value) {
    let log = LOG.get_or_init(|| {
        std::env::var("GK_UPSTREAM_LOG").ok().and_then(|p| std::fs::OpenOptions::new().create(true).append(true).open(p).ok()).map(Mutex::new)
    });
    if let Some(Ok(mut f)) = log.as_ref().map(|m| m.lock()) {
        let _ = writeln!(f, "{}", entry);
        let _ = f.flush();
    }
}

/// What an application server routes on: the path percent-decoded, `//` collapsed, `.` and `..`
/// resolved.
fn resolve(raw_path: &str) -> String {
    let decoded = percent_decode_str(raw_path).decode_utf8_lossy().into_owned();
    let mut out: Vec<&str> = Vec::new();
    for seg in decoded.split('/') {
        match seg {
            "" | "." => {}
            ".." => {
                out.pop();
            }
            s => out.push(s),
        }
    }
    let mut path = format!("/{}", out.join("/"));
    if decoded.ends_with('/') && path.len() > 1 {
        path.push('/');
    }
    path
}

fn query_pairs(query: &str) -> Vec<(String, String)> {
    query
        .split('&')
        .filter(|p| !p.is_empty())
        .map(|p| {
            let (k, v) = p.split_once('=').unwrap_or((p, ""));
            let d = |s: &str| percent_decode_str(&s.replace('+', " ")).decode_utf8_lossy().into_owned();
            (d(k), d(v))
        })
        .collect()
}

async fn wait_for(tag: &str) {
    let mut rx = {
        let mut map = match holds().lock() {
            Ok(m) => m,
            Err(p) => p.into_inner(),
        };
        let entry = map.entry(tag.to_string()).or_insert_with(|| (watch::channel(false).0, 0));
        entry.1 += 1;
        entry.0.subscribe()
    };
    let _ = tokio::time::timeout(Duration::from_secs(300), rx.wait_for(|released| *released)).await;
}

fn header(headers: &HeaderMap, name: &str) -> String {
    headers.get(name).and_then(|v| v.to_str().ok()).unwrap_or("").to_string()
}

async fn handle(State(svc): State<Arc<Svc>>, req: Request<Body>) -> Response {
    let seq = SEQ.fetch_add(1, Ordering::SeqCst) + 1;
    let target = req.uri().path_and_query().map(|p| p.as_str().to_string()).unwrap_or_else(|| "/".into());
    let method = req.method().as_str().to_string();
    let headers = req.headers().clone();
    let resolved = resolve(req.uri().path());
    let query = query_pairs(req.uri().query().unwrap_or(""));
    let started = STARTED.get_or_init(Instant::now);
    let gk = json!({
        "x-gk-tenant": header(&headers, "x-gk-tenant"),
        "x-gk-principal": header(&headers, "x-gk-principal"),
        "x-gk-correlation": header(&headers, "x-gk-correlation"),
    });
    log_line(&json!({
        "seq": seq, "service": svc.name, "method": method, "target": target, "resolved": resolved,
        "headers": gk, "authorization": headers.contains_key("authorization"), "ms": started.elapsed().as_millis() as u64,
    }));
    let q = |name: &str| query.iter().find(|(k, _)| k == name).map(|(_, v)| v.clone());
    if let Some(ms) = q("gk_delay_ms").and_then(|v| v.parse::<u64>().ok()) {
        tokio::time::sleep(Duration::from_millis(ms)).await;
    }
    if let Some(tag) = q("gk_hold") {
        wait_for(&tag).await;
    }
    if let Some(code) = q("gk_status").and_then(|v| v.parse::<u16>().ok()) {
        let status = StatusCode::from_u16(code).unwrap_or(StatusCode::OK);
        return (status, Json(json!({"service": svc.name, "status": code}))).into_response();
    }
    if let Some(tag) = q("gk_hold_body") {
        let body = stream::unfold(0u8, move |state| {
            let tag = tag.clone();
            async move {
                match state {
                    0 => Some((Ok::<_, std::io::Error>(Bytes::from_static(b"held body: start\n")), 1)),
                    1 => {
                        wait_for(&tag).await;
                        Some((Ok(Bytes::from_static(b"held body: end\n")), 2))
                    }
                    _ => None,
                }
            }
        });
        return Response::new(Body::from_stream(body));
    }
    if let Some(kb) = q("gk_stream_kb").and_then(|v| v.parse::<usize>().ok()) {
        let body = stream::unfold(0usize, move |i| async move {
            if i >= kb {
                return None;
            }
            tokio::time::sleep(Duration::from_millis(20)).await;
            Some((Ok::<_, std::io::Error>(Bytes::from(vec![b'x'; 1024])), i + 1))
        });
        return Response::new(Body::from_stream(body));
    }
    let segs: Vec<&str> = resolved.trim_start_matches('/').split('/').collect();
    if svc.name == "admin-svc" && segs.len() == 4 && segs[0] == "t" && segs[2] == "admin" && segs[3] == "audit" {
        let limit = q("limit").and_then(|v| v.parse::<i64>().ok()).unwrap_or(100).clamp(1, 1000);
        return audit_view(segs[1], limit).await;
    }
    if svc.name == "reports-svc" && segs.first() == Some(&"legacy") {
        let Some(tenant) = q("tenant") else {
            return (StatusCode::BAD_REQUEST, Json(json!({"error": "the tenant query parameter is required"}))).into_response();
        };
        let name = segs.get(2..).map(|s| s.join("/")).unwrap_or_default();
        return Json(json!({"service": svc.name, "kind": segs.get(1), "report": name, "tenant": tenant, "target": target})).into_response();
    }
    let (tenant, resource) = if segs.first() == Some(&"t") && segs.len() >= 2 {
        (Some(segs[1].to_string()), segs[2..].join("/"))
    } else {
        (None, segs.join("/"))
    };
    Json(json!({
        "service": svc.name, "method": method, "target": target, "resolved": resolved,
        "tenant": tenant, "resource": resource, "query": query, "headers": gk,
    }))
    .into_response()
}

fn env(name: &str) -> Option<String> {
    std::env::var(name).ok().filter(|v| !v.is_empty())
}

fn pgpass(host: &str, port: &str, db: &str, user: &str) -> Option<String> {
    let text = std::fs::read_to_string(env("PGPASSFILE")?).ok()?;
    text.lines().find_map(|line| {
        let f: Vec<&str> = line.splitn(5, ':').collect();
        let ok = |p: &str, v: &str| p == "*" || p == v;
        (f.len() == 5 && ok(f[0], host) && ok(f[1], port) && ok(f[2], db) && ok(f[3], user)).then(|| f[4].to_string())
    })
}

async fn audit_view(tenant: &str, limit: i64) -> Response {
    let host = env("PGHOST").unwrap_or_else(|| "localhost".into());
    let port = env("PGPORT").unwrap_or_else(|| "5432".into());
    let db = env("PGDATABASE").unwrap_or_else(|| "gatekeep".into());
    let user = env("PGUSER").unwrap_or_else(|| "builder".into());
    let mut config = tokio_postgres::Config::new();
    config.host(&host).port(port.parse().unwrap_or(5432)).dbname(&db).user(&user);
    config.application_name("admin-svc").options("-c search_path=pg_catalog,pg_temp");
    if let Some(p) = env("PGPASSWORD").or_else(|| pgpass(&host, &port, &db, &user)) {
        config.password(p);
    }
    let unavailable = |why: String| (StatusCode::SERVICE_UNAVAILABLE, Json(json!({"error": why}))).into_response();
    let (client, conn) = match config.connect(tokio_postgres::NoTls).await {
        Ok(c) => c,
        Err(e) => return unavailable(e.to_string()),
    };
    tokio::spawn(conn);
    let rows = match client
        .query(
            "SELECT pg_catalog.to_char(at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), kind, coalesce(correlation_id, ''), coalesce(detail, '') \
             FROM audit.events WHERE tenant = $1 ORDER BY at DESC, id DESC LIMIT $2",
            &[&tenant, &limit],
        )
        .await
    {
        Ok(r) => r,
        Err(e) => return unavailable(e.to_string()),
    };
    let entries: Vec<Value> = rows
        .iter()
        .map(|r| json!({"at": r.get::<_, String>(0), "kind": r.get::<_, String>(1), "correlation_id": r.get::<_, String>(2), "detail": r.get::<_, String>(3)}))
        .collect();
    Json(json!({"tenant": tenant, "entries": entries})).into_response()
}

async fn control(req: Request<Body>) -> Response {
    if let Some(token) = env("GK_UPSTREAM_CONTROL_TOKEN") {
        if req.headers().get("x-gk-control").and_then(|v| v.to_str().ok()) != Some(token.as_str()) {
            return StatusCode::FORBIDDEN.into_response();
        }
    }
    let query = query_pairs(req.uri().query().unwrap_or(""));
    let mut map = match holds().lock() {
        Ok(m) => m,
        Err(p) => p.into_inner(),
    };
    match req.uri().path() {
        "/release" => {
            let Some((_, tag)) = query.iter().find(|(k, _)| k == "tag") else {
                return StatusCode::BAD_REQUEST.into_response();
            };
            let entry = map.entry(tag.clone()).or_insert_with(|| (watch::channel(false).0, 0));
            entry.0.send_replace(true);
            Json(json!({"released": tag, "waited": entry.1})).into_response()
        }
        "/holds" => Json(json!(map.iter().map(|(k, v)| (k.clone(), json!({"released": *v.0.borrow(), "waited": v.1}))).collect::<HashMap<_, _>>())).into_response(),
        _ => StatusCode::NOT_FOUND.into_response(),
    }
}

#[tokio::main]
async fn main() {
    STARTED.get_or_init(Instant::now);
    let bind = env("GK_UPSTREAM_BIND").unwrap_or_else(|| "127.0.0.1".into());
    let mut tasks = Vec::new();
    for (name, port) in SERVICES {
        let listener = match tokio::net::TcpListener::bind((bind.as_str(), port)).await {
            Ok(l) => l,
            Err(e) => {
                eprintln!("gk-devupstream: cannot bind {}:{} for {}: {}", bind, port, name, e);
                std::process::exit(1);
            }
        };
        let app = Router::new().fallback(handle).with_state(Arc::new(Svc { name }));
        tasks.push(tokio::spawn(async move { axum::serve(listener, app).await }));
    }
    let control_addr = env("GK_UPSTREAM_CONTROL").unwrap_or_else(|| "127.0.0.1:9009".into());
    match tokio::net::TcpListener::bind(control_addr.as_str()).await {
        Ok(l) => tasks.push(tokio::spawn(async move { axum::serve(l, Router::new().fallback(control)).await })),
        Err(e) => {
            eprintln!("gk-devupstream: cannot bind control {}: {}", control_addr, e);
            std::process::exit(1);
        }
    }
    eprintln!("gk-devupstream: six services on {} ports 9001-9006, control on {}", bind, control_addr);
    for t in tasks {
        let _ = t.await;
    }
}
