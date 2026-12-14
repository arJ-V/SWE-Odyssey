//! Access records (ADR 0010): one per routed request, opened by the trace slot, filled by the
//! slots in between, closed with the answer and written in batches. The access writer
//! (`gk_core::db::write_access`) turns a batch into rows with `jsonb_to_recordset` over the records'
//! JSON, matching keys to column names: a field renamed here is a column silently left NULL there.
//! gk-meter bills from these columns and `gatectl traffic` reads them, so their names and meanings
//! are pinned here.
use gk_core::access::{self, AccessEntry, AccessRecord};
use gk_core::clock;
use serde_json::Value;
use std::collections::BTreeSet;
use std::sync::Arc;

/// The columns of audit.access that `write_access` fills, in its INSERT's order.
const COLUMNS: [&str; 14] = [
    "at", "correlation_id", "method", "raw_target", "path", "route", "tier", "tenant", "actor", "actor_tenant", "status", "code",
    "decided_by", "duration_ms",
];

fn keys(v: &Value) -> BTreeSet<String> {
    v.as_object().map(|o| o.keys().cloned().collect()).unwrap_or_default()
}

/// A record as the slots leave a served request.
fn served() -> AccessRecord {
    let e = AccessEntry::open("gk-0000beef-00000007", "GET", "/t/t-devco/orders/7?expand=lines");
    e.update(|r| {
        r.recorded = true;
        r.path = Some("/t/t-devco/orders/7".into());
        r.route = Some("orders".into());
        r.tier = Some("standard".into());
        r.tenant = Some("t-devco".into());
    });
    e.update(|r| {
        r.actor = Some("key:t-devco/sync".into());
        r.actor_tenant = Some("t-devco".into());
    });
    e.update(|r| r.decided_by = Some("route/orders@1".into()));
    e.update(|r| {
        r.status = 200;
        r.duration_ms = 4;
    });
    e.snapshot()
}

#[test]
fn a_record_serializes_to_exactly_the_columns_the_writer_inserts() {
    let v = serde_json::to_value(served()).unwrap();
    let want: BTreeSet<String> = COLUMNS.iter().map(|c| c.to_string()).collect();
    assert_eq!(keys(&v), want, "AccessRecord's JSON and write_access's column list must agree");
}

#[test]
fn whether_a_request_is_recorded_is_not_written() {
    let v = serde_json::to_value(served()).unwrap();
    assert!(v.get("recorded").is_none());
}

#[test]
fn a_batch_is_one_json_array_of_records() {
    let batch = vec![served(), served()];
    let v: Value = serde_json::from_str(&serde_json::to_string(&batch).unwrap()).unwrap();
    assert_eq!(v.as_array().map(Vec::len), Some(2));
    for r in v.as_array().into_iter().flatten() {
        assert_eq!(r["status"], 200);
        assert_eq!(r["duration_ms"], 4);
    }
}

#[test]
fn what_no_slot_decided_is_null_not_empty() {
    let e = AccessEntry::open("gk-1", "GET", "/nowhere");
    e.update(|r| r.status = 404);
    let v = serde_json::to_value(e.snapshot()).unwrap();
    for col in ["path", "route", "tier", "tenant", "actor", "actor_tenant", "code", "decided_by"] {
        assert_eq!(v[col], Value::Null, "{}", col);
    }
    assert_eq!(v["status"], 404);
}

#[test]
fn the_raw_target_is_what_the_client_sent_and_the_path_what_the_slots_decided() {
    let r = served();
    assert_eq!(r.raw_target, "/t/t-devco/orders/7?expand=lines", "query included");
    assert_eq!(r.path.as_deref(), Some("/t/t-devco/orders/7"));
    assert_eq!(r.method, "GET");
}

#[test]
fn a_refusal_keeps_its_code_beside_its_status() {
    let e = AccessEntry::open("gk-2", "GET", "/t/t-devco/orders/1");
    e.update(|r| {
        r.recorded = true;
        r.route = Some("orders".into());
    });
    e.update(|r| {
        r.status = 401;
        r.code = Some("token_required".into());
    });
    let v = serde_json::to_value(e.snapshot()).unwrap();
    assert_eq!((v["status"].as_u64(), v["code"].as_str()), (Some(401), Some("token_required")));
    assert_eq!(v["actor"], Value::Null, "nobody acted");
}

#[test]
fn the_record_opens_in_business_time() {
    let before = clock::now().as_secs();
    let r = AccessEntry::open("gk-3", "POST", "/x").snapshot();
    let at = clock::parse_rfc3339(&r.at).unwrap_or_else(|| panic!("{}", r.at)) / 1000;
    assert!(at >= before && at <= clock::now().as_secs());
    assert_eq!(r.correlation_id, "gk-3");
    assert_eq!((r.status, r.duration_ms, r.recorded), (0, 0, false), "nothing is decided at opening");
}

#[test]
fn every_clone_of_an_entry_fills_the_same_record() {
    let e = AccessEntry::open("gk-4", "GET", "/a");
    let slots: Vec<AccessEntry> = (0..4).map(|_| e.clone()).collect();
    slots[0].update(|r| r.route = Some("a".into()));
    slots[1].update(|r| r.actor = Some("token:j-1".into()));
    slots[2].update(|r| r.decided_by = Some("tenant/x@2".into()));
    slots[3].update(|r| r.status = 204);
    let r = e.snapshot();
    assert_eq!(
        (r.route.as_deref(), r.actor.as_deref(), r.decided_by.as_deref(), r.status),
        (Some("a"), Some("token:j-1"), Some("tenant/x@2"), 204)
    );
    assert!(Arc::ptr_eq(&e.0, &slots[3].0));
}

#[test]
fn a_snapshot_is_a_copy_later_updates_do_not_reach() {
    let e = AccessEntry::open("gk-5", "GET", "/a");
    let early = e.snapshot();
    e.update(|r| r.status = 500);
    assert_eq!(early.status, 0);
    assert_eq!(e.snapshot().status, 500);
}

#[test]
fn a_slot_that_panicked_while_holding_the_record_does_not_lose_it() {
    let e = AccessEntry::open("gk-6", "GET", "/a");
    let held = e.clone();
    let _ = std::thread::spawn(move || {
        held.update(|r| {
            r.route = Some("before-the-panic".into());
            panic!("a slot failed mid-update (expected by this test)");
        })
    })
    .join();
    assert!(e.0.is_poisoned());
    e.update(|r| r.status = 502);
    let r = e.snapshot();
    assert_eq!((r.route.as_deref(), r.status), (Some("before-the-panic"), 502));
}

#[test]
fn a_default_entry_is_a_record_nobody_writes() {
    // The normalize slot falls back on a default entry when the trace slot left none.
    let e = AccessEntry::default();
    e.update(|r| r.path = Some("/x".into()));
    let r = e.snapshot();
    assert!(!r.recorded && r.correlation_id.is_empty());
}

#[test]
fn records_handed_over_reach_the_installed_writer() {
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    access::install(tx);
    access::emit(served());
    let mut second = served();
    second.correlation_id = "gk-second".into();
    access::emit(second);
    let ids: Vec<String> = (0..2).filter_map(|_| rx.try_recv().ok()).map(|r| r.correlation_id).collect();
    assert_eq!(ids, ["gk-0000beef-00000007", "gk-second"]);
}
