//! Issuance end to end, without a database: a token request as the gateway receives it, the rows
//! the issuing transaction would read, and the token checked the way the auth slot checks every
//! bearer value (ADR 0014). The snapshots here hold only what issuing and verifying read: the scope
//! catalog and each tenant's keys.
use gk_auth::issuer::{self, AtIssue, Client, Grant, KeyRing, Media, Params, LIFETIMES};
use gk_auth::{authn, token, Principal, Scheme};
use gk_core::config::ConfigRows;
use gk_core::snapshot::Snapshot;
use std::collections::BTreeSet;

// Three made-up plans, widest first. What production's plans grant is production's (gk.plan_scopes);
// the issuer reads it at issue and nothing here depends on it.
const FULL: &[&str] = &["orders:read", "orders:write", "invoices:read", "files:read", "files:write", "bulk:export", "support:read"];
const CORE: &[&str] = &["orders:read", "orders:write", "invoices:read", "files:read", "files:write", "bulk:export"];
const LITE: &[&str] = &["orders:read", "orders:write", "invoices:read"];

fn v(xs: &[&str]) -> Vec<String> {
    xs.iter().map(|s| s.to_string()).collect()
}

fn catalog() -> BTreeSet<String> {
    let mut c: BTreeSet<String> = FULL.iter().map(|s| s.to_string()).collect();
    c.extend(["sync:read", "admin:manage"].iter().map(|s| s.to_string()));
    c
}

/// Business time now, as the issuer and `token::verify` both read it.
fn now() -> i64 {
    gk_core::clock::now().as_secs()
}

struct World {
    snap: Snapshot,
    rings: Vec<KeyRing>,
}

impl World {
    fn new(rings: Vec<KeyRing>) -> World {
        World { snap: snapshot_of(&rings), rings }
    }

    fn ring(&self, tenant: &str) -> &KeyRing {
        self.rings.iter().find(|r| r.tenant() == tenant).expect("a ring for the tenant")
    }
}

fn snapshot_of(rings: &[KeyRing]) -> Snapshot {
    let mut rows = ConfigRows::default();
    rows.scopes = catalog();
    for r in rings {
        if let Some(k) = r.signing() {
            rows.token_keys.insert(r.tenant().to_string(), k.secret.clone());
        }
        rows.verify_keys.insert(r.tenant().to_string(), r.verify_set());
    }
    Snapshot::from_rows(1, rows)
}

fn ring(tenant: &str, seed: u8) -> KeyRing {
    KeyRing::new(tenant, vec![(format!("k{}", seed), vec![seed; 32], true, false)]).expect("ring")
}

fn key(tenant: &str, name: &str, scopes: &[&str]) -> Principal {
    Principal::Key { tenant: tenant.into(), name: name.into(), scopes: v(scopes) }
}

/// The handler's path: the form, the grant, the client confirmed against its row, the issue.
fn request(w: &World, principal: &Principal, body: &str, plan: &str, plan_scopes: &[&str], jti: &str) -> Result<issuer::Issued, String> {
    let params = Params::parse(Media::Form, body.as_bytes())?;
    let grant = Grant::from_params(&params, &LIFETIMES).map_err(|e| format!("{}: {:?}", e.code, e.detail))?;
    let client = Client::of(principal).map_err(|e| e.code.to_string())?;
    let row = Some(client.scopes.clone());
    let client = client.confirmed(row).map_err(|e| e.code.to_string())?;
    let plan_scopes = v(plan_scopes);
    let at = AtIssue { client: &client, plan, plan_scopes: &plan_scopes, keys: w.ring(&client.tenant), now: now() };
    issuer::issue(&w.snap, &at, &grant, jti.to_string()).map_err(|e| format!("{}: {}", e.code, e.detail.unwrap_or_default()))
}

#[test]
fn an_issued_token_is_a_root_token_the_gateway_accepts() {
    let w = World::new(vec![ring("t-devco", 7)]);
    let issued = request(&w, &key("t-devco", "erp", &["orders:read", "orders:write", "invoices:read"]), "grant_type=client_credentials", "core", CORE, "t-000000000000000000000001")
        .expect("issued");
    let found = authn::find(Scheme::Bearer, &issued.token).map(|a| a.kind);
    assert_eq!(found, Some("token"), "the auth slot takes it as a token, not a key");
    let claims = token::verify(&w.snap, &issued.token).expect("verifies");
    assert_eq!(claims, issued.claims);
    assert_eq!(claims.ten, "t-devco");
    assert_eq!(claims.sub, "client:erp");
    assert_eq!(claims.scp, v(&["invoices:read", "orders:read", "orders:write"]));
    assert!(claims.par.is_none() && claims.pfx.is_none());
    assert_eq!(claims.exp - issued.issued_at, LIFETIMES.default_s);
}

#[test]
fn the_token_is_of_the_keys_tenant_whatever_is_asked() {
    let w = World::new(vec![ring("t-devco", 7), ring("t-devlab", 8)]);
    let body = "grant_type=client_credentials&client_id=t-devlab%2Ferp";
    let refused = request(&w, &key("t-devco", "erp", &["orders:read"]), body, "core", CORE, "t-2");
    assert!(refused.as_ref().err().map(|e| e.starts_with("bad_request")).unwrap_or(false), "{:?}", refused);
    let issued = request(&w, &key("t-devco", "erp", &["orders:read"]), "grant_type=client_credentials&client_id=t-devco%2Ferp", "core", CORE, "t-3");
    assert_eq!(issued.map(|i| i.claims.ten).ok().as_deref(), Some("t-devco"));
}

#[test]
fn scopes_are_the_keys_that_the_plan_grants_at_issue() {
    let w = World::new(vec![ring("t-devlab", 3)]);
    let reporting = key("t-devlab", "reporting", &["orders:read", "invoices:read", "files:read", "bulk:export"]);
    let under_core = request(&w, &reporting, "grant_type=client_credentials", "core", CORE, "t-4").expect("issued under core");
    assert_eq!(under_core.claims.scp, v(&["bulk:export", "files:read", "invoices:read", "orders:read"]));
    // The tenant moves to lite. Tokens issued from now on lose what lite does not grant; the one
    // already out keeps its scopes until it expires (ADR 0002).
    let under_lite = request(&w, &reporting, "grant_type=client_credentials", "lite", LITE, "t-5").expect("issued under lite");
    assert_eq!(under_lite.claims.scp, v(&["invoices:read", "orders:read"]));
    let still = token::verify(&w.snap, &under_core.token).expect("the earlier token still verifies");
    assert_eq!(still.scp, v(&["bulk:export", "files:read", "invoices:read", "orders:read"]));
    let asked = request(&w, &reporting, "grant_type=client_credentials&scope=files%3Aread", "lite", LITE, "t-6");
    let err = asked.err().unwrap_or_default();
    assert!(err.contains("files:read") && err.contains("plan"), "{}", err);
}

#[test]
fn a_key_carrying_support_read_is_issued_it_where_the_plan_grants_it() {
    let w = World::new(vec![ring("t-devco", 1)]);
    let inventory = key("t-devco", "inventory", &["orders:read", "orders:write", "files:read", "bulk:export", "support:read"]);
    let issued = request(&w, &inventory, "grant_type=client_credentials", "full", FULL, "t-7").expect("issued");
    assert!(issued.claims.scp.contains(&"support:read".to_string()), "{:?}", issued.claims.scp);
    // The same key under a plan without it: not issued, whatever the key row says.
    let core = request(&w, &inventory, "grant_type=client_credentials", "core", CORE, "t-8").expect("issued");
    assert!(!core.claims.scp.contains(&"support:read".to_string()), "{:?}", core.claims.scp);
}

#[test]
fn a_scope_named_must_be_issuable_or_nothing_is_issued() {
    let w = World::new(vec![ring("t-devco", 7)]);
    let erp = key("t-devco", "erp", &["orders:read", "orders:write", "invoices:read"]);
    let one = request(&w, &erp, "grant_type=client_credentials&scope=orders%3Aread", "core", CORE, "t-9").expect("issued");
    assert_eq!(one.claims.scp, v(&["orders:read"]));
    assert_eq!(one.response().scope, "orders:read");
    for (body, why) in [
        ("grant_type=client_credentials&scope=orders%3Aread+files%3Aread", "files:read is not on the key"),
        ("grant_type=client_credentials&scope=order%3Aread", "no such scope"),
        ("grant_type=client_credentials&scope=admin%3Amanage", "not on the key, not in the plan"),
    ] {
        let r = request(&w, &erp, body, "core", CORE, "t-10");
        assert!(r.as_ref().err().map(|e| e.starts_with("bad_request")).unwrap_or(false), "{}: {:?}", why, r.map(|i| i.claims.scp));
    }
}

#[test]
fn the_lifetime_asked_for_is_the_lifetime_given() {
    let w = World::new(vec![ring("t-devco", 7)]);
    let erp = key("t-devco", "erp", &["orders:read"]);
    let short = request(&w, &erp, "grant_type=client_credentials&expires_in=300", "core", CORE, "t-11").expect("issued");
    assert_eq!(short.claims.exp - short.issued_at, 300);
    assert_eq!(short.response().expires_in, 300);
    let long = request(&w, &erp, "grant_type=client_credentials&expires_in=86400", "core", CORE, "t-12");
    assert!(long.is_err(), "a day is longer than the issuer gives");
}

#[test]
fn a_revoked_key_is_issued_nothing_even_while_the_snapshot_holds_it() {
    let w = World::new(vec![ring("t-devco", 7)]);
    let client = Client::of(&key("t-devco", "erp", &["orders:read"])).expect("a key is a client");
    // The issuing transaction finds no unrevoked row for the presented key.
    assert_eq!(client.confirmed(None).err().map(|e| e.code), Some("key_invalid"));
    // The row's scopes now are what counts, not the snapshot's.
    let client = Client::of(&key("t-devco", "erp", &["orders:read", "invoices:read"])).expect("client");
    let client = client.confirmed(Some(v(&["orders:read"]))).expect("confirmed");
    let plan = v(CORE);
    let at = AtIssue { client: &client, plan: "core", plan_scopes: &plan, keys: w.ring("t-devco"), now: now() };
    let grant = Grant { scopes: None, lifetime_s: 3600, client_id: None };
    let issued = issuer::issue(&w.snap, &at, &grant, "t-13".into()).expect("issued");
    assert_eq!(issued.claims.scp, v(&["orders:read"]));
}

#[test]
fn credentials_that_are_not_keys_are_not_clients() {
    let token = Principal::Token(token::Claims {
        jti: "t-14".into(),
        ten: "t-devco".into(),
        sub: "integration".into(),
        scp: v(&["orders:read"]),
        exp: i64::MAX,
        pfx: None,
        par: None,
    });
    assert_eq!(Client::of(&token).err().map(|e| e.code), Some("credential_not_accepted"));
}

#[test]
fn a_json_body_reads_like_the_form() {
    let w = World::new(vec![ring("t-devco", 7)]);
    let params = Params::parse(Media::Json, br#"{"grant_type": "client_credentials", "scope": "orders:read", "expires_in": 900}"#).expect("json");
    let grant = Grant::from_params(&params, &LIFETIMES).expect("grant");
    let client = Client::of(&key("t-devco", "erp", &["orders:read", "orders:write"])).expect("client");
    let plan = v(CORE);
    let at = AtIssue { client: &client, plan: "core", plan_scopes: &plan, keys: w.ring("t-devco"), now: now() };
    let issued = issuer::issue(&w.snap, &at, &grant, "t-15".into()).expect("issued");
    assert_eq!((issued.claims.scp.clone(), issued.claims.exp - issued.issued_at), (v(&["orders:read"]), 900));
}

#[test]
fn the_record_is_what_the_console_lists() {
    let w = World::new(vec![ring("t-devco", 7)]);
    let issued = request(&w, &key("t-devco", "erp", &["orders:read"]), "grant_type=client_credentials", "core", CORE, "t-16").expect("issued");
    let rec = issued.record();
    assert_eq!((rec.jti.as_str(), rec.tenant.as_str(), rec.sub.as_str()), ("t-16", "t-devco", "client:erp"));
    assert_eq!(rec.scopes, issued.claims.scp);
    assert_eq!((rec.issued_at, rec.exp), (issued.issued_at, issued.claims.exp));
    assert_eq!(issuer::client::issued_to(&rec.sub), Some("erp"));
}

#[test]
fn a_revoked_jti_stops_an_issued_token() {
    let w = World::new(vec![ring("t-devco", 7)]);
    let issued = request(&w, &key("t-devco", "erp", &["orders:read"]), "grant_type=client_credentials", "core", CORE, "t-17").expect("issued");
    assert!(token::verify(&w.snap, &issued.token).is_ok());
    // `gatectl credentials revoke t-17` sets gk.tokens.revoked; the next snapshot carries it.
    let mut rows = ConfigRows::default();
    rows.scopes = catalog();
    rows.verify_keys.insert("t-devco".into(), w.ring("t-devco").verify_set());
    rows.revoked.insert("t-17".into());
    let after = Snapshot::from_rows(2, rows);
    assert_eq!(token::verify(&after, &issued.token).err().map(|e| e.code), Some("token_revoked"));
}
