//! Who a request is, as everything after the auth slot sees it (ADR 0002). Three strings of a
//! principal leave the gateway and are kept elsewhere, so their spelling is a contract:
//!
//! - `id()`: `token:<jti>` or `key:<tenant>/<name>`; the proxy sends it upstream as
//!   `X-GK-Principal`, the access record keeps it as `actor`, gk-meter bills by the actor's tenant
//!   and a `principal`-keyed limiter counts by it;
//! - `label()`: `<tenant>/<jti>` or `<tenant>/<name>`, what policy patterns match after the kind
//!   (`token:t-acme/*`, `key:t-platform/sync`);
//! - `kind()`: what a rule's principal pattern names before the colon.
//!
//! API keys are stored as the SHA-256 of the presented key (gk.api_keys.key_hash), which the
//! console and `gatectl credentials` compute the same way.
use gk_auth::token::Claims;
use gk_auth::{apikey, Principal};
use gk_core::config::{ApiKeyRow, ConfigRows};
use gk_core::snapshot::Snapshot;
use serde_json::json;

const SYNC_KEY: &str = "gkk_7f3a9c2e5b1d4068a9e7c3b2f1d0e5a4";

fn key(tenant: &str, name: &str, scopes: &[&str]) -> Principal {
    Principal::Key { tenant: tenant.into(), name: name.into(), scopes: scopes.iter().map(|s| s.to_string()).collect() }
}

fn token(jti: &str, tenant: &str, scopes: &[&str]) -> Principal {
    let c: Claims = serde_json::from_value(json!({ "jti": jti, "ten": tenant, "sub": "s", "scp": scopes, "exp": 4_102_444_800i64 })).unwrap();
    Principal::Token(c)
}

fn snap() -> Snapshot {
    let mut rows = ConfigRows::default();
    rows.api_keys.insert(
        apikey::hash(SYNC_KEY),
        ApiKeyRow { tenant: "t-devco".into(), name: "warehouse-sync".into(), scopes: vec!["orders:read".into(), "sync:read".into()] },
    );
    Snapshot::from_rows(1, rows)
}

#[test]
fn a_key_is_stored_as_the_lower_case_hex_sha256_of_what_is_presented() {
    // sha256("gkk_example"), computed independently.
    assert_eq!(apikey::hash("gkk_example"), "37522d51a0b708372f6da2ab4d1824da97a9c74ffbe729062f47aedce8ce4071");
    let h = apikey::hash(SYNC_KEY);
    assert_eq!(h.len(), 64);
    assert!(h.chars().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()));
    assert_ne!(apikey::hash("gkk_a"), apikey::hash("gkk_b"));
}

#[test]
fn a_presented_key_finds_its_row_by_hash() {
    let row = apikey::lookup(&snap(), SYNC_KEY).unwrap();
    assert_eq!((row.tenant.as_str(), row.name.as_str()), ("t-devco", "warehouse-sync"));
}

#[test]
fn an_unknown_or_malformed_key_is_key_invalid() {
    for bad in ["gkk_unknown", "gkk_", "", "7f3a9c2e5b1d4068a9e7c3b2f1d0e5a4", &SYNC_KEY.to_uppercase(), &format!("{} ", SYNC_KEY)] {
        let e = apikey::lookup(&snap(), bad).err().unwrap_or_else(|| panic!("{:?} was taken", bad));
        assert_eq!((e.code, e.slot), ("key_invalid", "auth"), "{:?}", bad);
    }
    let by_hash = apikey::hash(SYNC_KEY);
    assert!(apikey::lookup(&snap(), &by_hash).is_err(), "the stored hash is not itself a key");
}

#[test]
fn an_authenticated_key_is_a_key_principal_with_the_rows_scopes() {
    let p = apikey::authenticate(&snap(), SYNC_KEY).unwrap();
    assert!(matches!(p, Principal::Key { .. }));
    assert_eq!(p.kind(), "key");
    assert_eq!(p.tenant(), "t-devco");
    assert_eq!(p.scopes(), ["orders:read", "sync:read"]);
}

#[test]
fn identities_are_spelt_as_upstreams_and_records_keep_them() {
    assert_eq!(key("t-devco", "warehouse-sync", &[]).id(), "key:t-devco/warehouse-sync");
    assert_eq!(token("j-41", "t-devlab", &[]).id(), "token:j-41");
}

#[test]
fn labels_are_what_policy_patterns_match_after_the_kind() {
    assert_eq!(key("t-devco", "warehouse-sync", &[]).label(), "t-devco/warehouse-sync");
    assert_eq!(token("j-41", "t-devlab", &[]).label(), "t-devlab/j-41");
}

#[test]
fn a_credential_fixes_its_tenant() {
    assert_eq!(key("t-devco", "k", &[]).tenant(), "t-devco");
    assert_eq!(token("j-1", "t-devlab", &[]).tenant(), "t-devlab");
}

#[test]
fn scopes_are_held_exactly_as_issued() {
    let p = token("j-2", "t-devco", &["orders:read", "files:read"]);
    assert!(p.has_scope("orders:read"));
    assert!(!p.has_scope("orders"), "no prefix matching");
    assert!(!p.has_scope("orders:*"), "no wildcards");
    assert!(!p.has_scope("ORDERS:READ"), "no case folding");
    assert!(!key("t-devco", "k", &[]).has_scope("orders:read"));
}

#[test]
fn every_kind_a_credential_produces_is_listed_once() {
    assert!(Principal::KINDS.contains(&"token") && Principal::KINDS.contains(&"key"));
    let mut sorted = Principal::KINDS.to_vec();
    sorted.sort();
    sorted.dedup();
    assert_eq!(sorted.len(), Principal::KINDS.len());
    for p in [key("t", "k", &[]), token("j", "t", &[])] {
        assert!(Principal::KINDS.contains(&p.kind()), "{}", p.kind());
    }
}

#[test]
fn an_identity_is_a_valid_header_value_for_every_well_formed_name() {
    for p in [key("t-devco", "warehouse-sync", &[]), token("c-00ff00ff00ff00ff00ff00ff", "t-devco", &[])] {
        assert!(http::HeaderValue::from_str(&p.id()).is_ok(), "{}", p.id());
    }
}
