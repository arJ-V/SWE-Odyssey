//! Key rotation as the gateway lives through it (ADR 0002 "Keys", ADR 0014, runbook
//! key-rotation.md): the database changes first (`gatectl credentials rotate-key`, `retire-key`),
//! the snapshot follows on the notification, and between the two nothing issued may be refused by
//! the gateway that issued it. Tokens are checked with `token::verify`, as the auth slot does.
use gk_auth::issuer::{self, AtIssue, Client, Grant, KeyRing, KeyState};
use gk_auth::token;
use gk_core::config::ConfigRows;
use gk_core::snapshot::Snapshot;

const TENANT: &str = "t-devlab";

fn v(xs: &[&str]) -> Vec<String> {
    xs.iter().map(|s| s.to_string()).collect()
}

/// The snapshot gk-core would load from these rows: the active key, and every key that verifies.
fn loaded(ring: &KeyRing, generation: u64) -> Snapshot {
    let mut rows = ConfigRows::default();
    rows.scopes = v(&["orders:read", "orders:write", "files:read"]).into_iter().collect();
    if let Some(k) = ring.signing() {
        rows.token_keys.insert(TENANT.into(), k.secret.clone());
    }
    rows.verify_keys.insert(TENANT.into(), ring.verify_set());
    Snapshot::from_rows(generation, rows)
}

fn client() -> Client {
    Client { tenant: TENANT.into(), name: "pos".into(), scopes: v(&["orders:read", "orders:write"]) }
}

fn issue(snap: &Snapshot, ring: &KeyRing, jti: &str) -> Result<issuer::Issued, &'static str> {
    let c = client();
    let plan = v(&["orders:read", "orders:write", "files:read"]);
    let at = AtIssue { client: &c, plan: "core", plan_scopes: &plan, keys: ring, now: gk_core::clock::now().as_secs() };
    issuer::issue(snap, &at, &Grant { scopes: None, lifetime_s: 3600, client_id: None }, jti.into()).map_err(|e| e.code)
}

fn verdict(snap: &Snapshot, t: &str) -> &'static str {
    match token::verify(snap, t) {
        Ok(_) => "ok",
        Err(e) => e.code,
    }
}

fn first() -> KeyRing {
    KeyRing::new(TENANT, vec![("k-a".to_string(), vec![0x25; 32], true, false)]).expect("ring")
}

#[test]
fn a_rotation_keeps_every_issued_token_and_moves_issuance_to_the_new_key() {
    let ring = first();
    let snap = loaded(&ring, 1);
    let a = issue(&snap, &ring, "t-a").expect("issued under k-a");
    assert_eq!(a.kid, "k-a");

    // rotate-key commits; the gateway has not rebuilt yet.
    let rotated = ring.rotate("k-b", vec![0x26; 32]).expect("rotated");
    assert_eq!(rotated.get("k-a").map(|k| k.state), Some(KeyState::VerifyOnly));
    assert_eq!(issue(&snap, &rotated, "t-b"), Err("internal"), "never signed with a key the gateway does not hold");
    assert_eq!(verdict(&snap, &a.token), "ok");

    // NOTIFY gk_config: the next generation holds both keys, the new one first.
    let snap = loaded(&rotated, 2);
    let b = issue(&snap, &rotated, "t-b").expect("issued under k-b");
    assert_eq!(b.kid, "k-b");
    assert_eq!(verdict(&snap, &a.token), "ok", "a root under the verify-only key still verifies");
    assert_eq!(verdict(&snap, &b.token), "ok");
    assert_eq!(rotated.signed_by(&a.token).map(|k| (k.kid.as_str(), k.state)), Some(("k-a", KeyState::VerifyOnly)));
}

#[test]
fn retiring_the_old_key_ends_what_it_signed_and_nothing_else() {
    let rotated = first().rotate("k-b", vec![0x26; 32]).expect("rotated");
    let before = loaded(&first(), 1);
    let a = issue(&before, &first(), "t-a").expect("issued under k-a");
    let snap = loaded(&rotated, 2);
    let b = issue(&snap, &rotated, "t-b").expect("issued under k-b");

    let retired = rotated.retire("k-a").expect("retired");
    let snap = loaded(&retired, 3);
    assert_eq!(verdict(&snap, &a.token), "token_invalid");
    assert_eq!(verdict(&snap, &b.token), "ok");
    assert_eq!(retired.signed_by(&a.token).map(|k| k.state), Some(KeyState::Retired), "the record still says which key it was");
    assert!(retired.retire("k-b").is_err(), "the active key is never retired");
}

#[test]
fn two_rotations_leave_two_verifying_keys_until_one_is_retired() {
    let r1 = first();
    let a = issue(&loaded(&r1, 1), &r1, "t-a").expect("a");
    let r2 = r1.rotate("k-b", vec![0x26; 32]).expect("r2");
    let b = issue(&loaded(&r2, 2), &r2, "t-b").expect("b");
    let r3 = r2.rotate("k-c", vec![0x27; 32]).expect("r3");
    let snap = loaded(&r3, 3);
    let c = issue(&snap, &r3, "t-c").expect("c");
    let states: Vec<(&str, KeyState)> = r3.keys().iter().map(|k| (k.kid.as_str(), k.state)).collect();
    assert_eq!(states, vec![("k-c", KeyState::Active), ("k-b", KeyState::VerifyOnly), ("k-a", KeyState::VerifyOnly)]);
    for (t, name) in [(&a, "a"), (&b, "b"), (&c, "c")] {
        assert_eq!(verdict(&snap, &t.token), "ok", "{}", name);
    }
    let r4 = r3.retire("k-a").expect("r4");
    let snap = loaded(&r4, 4);
    assert_eq!((verdict(&snap, &a.token), verdict(&snap, &b.token), verdict(&snap, &c.token)), ("token_invalid", "ok", "ok"));
}

#[test]
fn a_tenant_with_no_active_key_issues_nothing_and_keeps_verifying() {
    let r1 = first();
    let a = issue(&loaded(&r1, 1), &r1, "t-a").expect("a");
    // Every key rotated out by hand and none made active: what `rotate-key` never leaves, but a
    // repair could.
    let none_active = KeyRing::new(TENANT, vec![("k-a".to_string(), vec![0x25; 32], false, false)]).expect("ring");
    let snap = loaded(&none_active, 2);
    assert_eq!(issue(&snap, &none_active, "t-x"), Err("internal"));
    assert_eq!(verdict(&snap, &a.token), "ok");
}

#[test]
fn a_key_verifies_only_its_own_tenants_tokens() {
    let ring = first();
    let snap = loaded(&ring, 1);
    let a = issue(&snap, &ring, "t-a").expect("a");
    // The same claims, re-signed by this tenant's key but naming another tenant, are another
    // tenant's token: verified with that tenant's keys, which this snapshot does not hold.
    let mut claims = a.claims.clone();
    claims.ten = "t-other".into();
    let forged = token::sign(&[0x25; 32], &claims).expect("signed");
    assert_eq!(verdict(&snap, &forged), "token_invalid");
}

#[test]
fn tokens_from_before_and_after_a_rotation_carry_the_same_claims_shape() {
    let r1 = first();
    let a = issue(&loaded(&r1, 1), &r1, "t-a").expect("a");
    let r2 = r1.rotate("k-b", vec![0x26; 32]).expect("r2");
    let b = issue(&loaded(&r2, 2), &r2, "t-b").expect("b");
    // Nothing in a token names its key: the claims differ only by id and expiry.
    assert_eq!((a.claims.ten.as_str(), a.claims.sub.as_str(), &a.claims.scp), (b.claims.ten.as_str(), b.claims.sub.as_str(), &b.claims.scp));
    assert!(!a.token.contains("k-a") && !b.token.contains("k-b"));
}
