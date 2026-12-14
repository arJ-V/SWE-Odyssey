//! The audit entry's shape (C9, ADR 0005). Three readers depend on it without sharing code with
//! the gateway: admin-svc's audit view (tenants read `detail`), gk-audit-export (ships `detail` and
//! `fields` to tenants' SIEMs, ADR 0013) and operators (`internal`). So the split between the three
//! text parts is the contract: what a tenant may read goes in `detail` or `fields`, what only an
//! operator may read goes in `internal`, and a constructor never moves one into the other.
use gk_core::audit::{self, limit_event, upstream_failure, AuditEvent};
use gk_core::clock;
use serde_json::{json, Value};
use std::collections::BTreeSet;

fn keys(v: &Value) -> BTreeSet<String> {
    v.as_object().map(|o| o.keys().cloned().collect()).unwrap_or_default()
}

fn set(xs: &[&str]) -> BTreeSet<String> {
    xs.iter().map(|s| s.to_string()).collect()
}

fn limit(decision: &str, retry: Option<u64>) -> AuditEvent {
    limit_event(
        "admin_window",
        "key:t-devco/sync",
        "admin-tenants",
        "admin",
        decision,
        retry,
        Some("t-devco".into()),
        "gk-00000001-00000002",
        "Too many admin requests.".into(),
        "window 60/60s, 61 seen".into(),
    )
}

#[test]
fn an_entry_serializes_with_the_columns_the_writer_inserts() {
    // gk_core::db::write_audit inserts kind, tenant, correlation_id, at, detail, internal, fields.
    let v = serde_json::to_value(limit("refused", Some(12))).unwrap();
    assert_eq!(keys(&v), set(&["kind", "tenant", "correlation_id", "at", "detail", "internal", "fields"]));
}

#[test]
fn a_limit_entry_has_the_limit_shape() {
    let e = limit("refused", Some(12));
    assert_eq!(e.kind, "limit");
    assert_eq!(e.tenant.as_deref(), Some("t-devco"));
    assert_eq!(e.correlation_id, "gk-00000001-00000002");
    assert_eq!(
        e.fields,
        json!({ "limiter": "admin_window", "key": "key:t-devco/sync", "route": "admin-tenants", "tier": "admin",
                "decision": "refused", "retry_after_s": 12 })
    );
}

#[test]
fn a_limit_entry_without_a_wait_still_carries_the_field() {
    let e = limit("admitted", None);
    assert_eq!(keys(&e.fields), set(&["limiter", "key", "route", "tier", "decision", "retry_after_s"]));
    assert_eq!(e.fields["retry_after_s"], Value::Null);
}

#[test]
fn the_caller_sets_detail_and_internal_and_they_stay_apart() {
    let e = limit("refused", Some(1));
    assert_eq!(e.detail, "Too many admin requests.");
    assert_eq!(e.internal, "window 60/60s, 61 seen");
    let shipped = json!({ "detail": e.detail, "fields": e.fields }).to_string();
    assert!(!shipped.contains("61 seen"), "internal text reached what tenants read: {}", shipped);
}

#[test]
fn an_upstream_failure_names_the_service_to_the_tenant_and_the_cause_to_operators() {
    let e = upstream_failure("orders-svc", "orders", Some("t-devlab".into()), "gk-1", "connect 127.0.0.1:9001: refused");
    assert_eq!(e.kind, "upstream_failure");
    assert_eq!(e.detail, "upstream orders-svc did not answer");
    assert_eq!(e.internal, "connect 127.0.0.1:9001: refused");
    assert_eq!(e.fields, json!({ "upstream": "orders-svc", "route": "orders" }));
    assert!(!e.detail.contains("127.0.0.1") && !e.fields.to_string().contains("127.0.0.1"));
}

#[test]
fn an_entry_without_a_tenant_is_an_operators_entry() {
    let e = upstream_failure("admin-svc", "ping", None, "gk-2", "timeout");
    assert_eq!(e.tenant, None);
    assert_eq!(serde_json::to_value(&e).unwrap()["tenant"], Value::Null, "the column is written, as NULL");
}

#[test]
fn entries_are_stamped_in_business_time_to_the_second() {
    let before = clock::now().as_secs();
    let e = limit("refused", None);
    let after = clock::now().as_secs();
    let at = clock::parse_rfc3339(&e.at).unwrap_or_else(|| panic!("not RFC 3339: {}", e.at)) / 1000;
    assert!(before <= at && at <= after, "{} not within [{}, {}]", e.at, before, after);
    assert_eq!(e.at.len(), "2026-03-02T09:00:00Z".len(), "whole seconds, UTC: {}", e.at);
    assert!(e.at.ends_with('Z'));
}

#[test]
fn emitted_entries_reach_the_installed_writer_in_order() {
    // The process has one audit sink (the gateway installs its writer at start); this test is the
    // only one here that installs it.
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    audit::install(tx);
    for i in 0..3 {
        audit::emit(upstream_failure("orders-svc", "orders", None, &format!("gk-{}", i), "x"));
    }
    let got: Vec<String> = (0..3).filter_map(|_| rx.try_recv().ok()).map(|e| e.correlation_id).collect();
    assert_eq!(got, ["gk-0", "gk-1", "gk-2"]);
    let (other, mut other_rx) = tokio::sync::mpsc::unbounded_channel();
    audit::install(other);
    audit::emit(upstream_failure("orders-svc", "orders", None, "gk-3", "x"));
    assert!(other_rx.try_recv().is_err(), "the first writer installed stays the writer");
    assert_eq!(rx.try_recv().map(|e| e.correlation_id).ok().as_deref(), Some("gk-3"));
}
