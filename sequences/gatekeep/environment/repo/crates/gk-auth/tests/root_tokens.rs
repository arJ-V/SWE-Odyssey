//! Root tokens (ADR 0002): `gk1.<base64url(claims)>.<base64url(hmac)>`, signed with the tenant's
//! active key and verified per request against the snapshot. What a partner holds today must keep
//! verifying, so the format, the signature input and the order of refusals are pinned here: a
//! token is first well-formed and signed by one of its tenant's verifying keys (`token_invalid`),
//! then unexpired in business time (`token_expired`), then unrevoked (`token_revoked`).
//!
//! Claims are written as JSON, the way a token carries them. Rotation and issuance have their own
//! files (rotation.rs, issuance.rs).
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use base64::Engine;
use gk_auth::token::{self, Claims};
use gk_auth::{apikey, Principal};
use gk_core::clock;
use gk_core::config::ConfigRows;
use gk_core::snapshot::Snapshot;
use hmac::{Hmac, Mac};
use serde_json::{json, Value};
use sha2::Sha256;

const KEY: &[u8] = b"devco-signing-key-0123456789abcdef";
const OLD: &[u8] = b"devco-previous-key-0123456789abcdef";
const LAB: &[u8] = b"devlab-signing-key-0123456789abcdef";

fn now() -> i64 {
    clock::now().as_secs()
}

fn claims(v: Value) -> Claims {
    serde_json::from_value(v).unwrap_or_else(|e| panic!("claims: {}", e))
}

fn devco(jti: &str, exp: i64) -> Claims {
    claims(json!({ "jti": jti, "ten": "t-devco", "sub": "integration:warehouse", "scp": ["orders:read", "files:read"], "exp": exp }))
}

fn snap(revoked: &[&str]) -> Snapshot {
    let mut rows = ConfigRows::default();
    rows.token_keys.insert("t-devco".into(), KEY.to_vec());
    rows.verify_keys.insert("t-devco".into(), vec![KEY.to_vec(), OLD.to_vec()]);
    rows.token_keys.insert("t-devlab".into(), LAB.to_vec());
    rows.verify_keys.insert("t-devlab".into(), vec![LAB.to_vec()]);
    rows.revoked = revoked.iter().map(|s| s.to_string()).collect();
    Snapshot::from_rows(1, rows)
}

fn verdict(s: &Snapshot, t: &str) -> String {
    match token::verify(s, t) {
        Ok(c) => format!("ok {}", c.jti),
        Err(e) => e.code.to_string(),
    }
}

/// The signature over a body text as an independent implementation computes it.
fn hmac_b64(key: &[u8], body: &str) -> String {
    let mut m = Hmac::<Sha256>::new_from_slice(key).unwrap();
    m.update(b"gk1.");
    m.update(body.as_bytes());
    URL_SAFE_NO_PAD.encode(m.finalize().into_bytes())
}

fn body_and_sig(t: &str) -> (&str, &str) {
    t.strip_prefix("gk1.").and_then(|r| r.split_once('.')).unwrap_or_else(|| panic!("not a root token: {}", t))
}

#[test]
fn a_token_is_three_dot_separated_parts_under_gk1() {
    let t = token::sign(KEY, &devco("j-1", now() + 600)).unwrap();
    let parts: Vec<&str> = t.split('.').collect();
    assert_eq!(parts.len(), 3, "{}", t);
    assert_eq!(parts[0], "gk1");
    assert!(parts[1..].iter().all(|p| !p.contains('=') && !p.contains('+') && !p.contains('/')), "base64url without padding: {}", t);
    assert_eq!(URL_SAFE_NO_PAD.decode(parts[2]).map(|s| s.len()).ok(), Some(32), "a SHA-256 MAC");
}

#[test]
fn the_signature_covers_the_prefix_and_the_claims_text_as_sent() {
    let t = token::sign(KEY, &devco("j-2", now() + 600)).unwrap();
    let (body, sig) = body_and_sig(&t);
    assert_eq!(sig, hmac_b64(KEY, body));
}

#[test]
fn the_claims_travel_as_json_with_optional_claims_left_out() {
    let t = token::sign(KEY, &devco("j-3", 1_900_000_000)).unwrap();
    let v: Value = serde_json::from_slice(&URL_SAFE_NO_PAD.decode(body_and_sig(&t).0).unwrap()).unwrap();
    assert_eq!(v, json!({ "jti": "j-3", "ten": "t-devco", "sub": "integration:warehouse", "scp": ["orders:read", "files:read"], "exp": 1_900_000_000 }));
    let limited = claims(json!({ "jti": "j-4", "ten": "t-devco", "sub": "s", "scp": [], "exp": 1, "pfx": "/t/t-devco/files" }));
    let t = token::sign(KEY, &limited).unwrap();
    let v: Value = serde_json::from_slice(&URL_SAFE_NO_PAD.decode(body_and_sig(&t).0).unwrap()).unwrap();
    assert_eq!(v["pfx"], "/t/t-devco/files");
}

#[test]
fn a_token_made_elsewhere_with_the_same_key_verifies() {
    // A token is data: any implementation of the format makes one the gateway accepts.
    let body = URL_SAFE_NO_PAD.encode(
        serde_json::to_vec(&json!({ "jti": "j-ext", "ten": "t-devco", "sub": "elsewhere", "scp": ["orders:read"], "exp": now() + 60 })).unwrap(),
    );
    let t = format!("gk1.{}.{}", body, hmac_b64(KEY, &body));
    assert_eq!(verdict(&snap(&[]), &t), "ok j-ext");
}

#[test]
fn signing_and_verifying_give_back_the_claims() {
    let c = devco("j-5", now() + 3600);
    let t = token::sign(KEY, &c).unwrap();
    assert_eq!(token::verify(&snap(&[]), &t).ok(), Some(c));
}

#[test]
fn a_key_rotated_out_but_not_retired_still_verifies() {
    let t = token::sign(OLD, &devco("j-6", now() + 3600)).unwrap();
    assert_eq!(verdict(&snap(&[]), &t), "ok j-6");
}

#[test]
fn a_token_signed_by_another_tenants_key_is_invalid() {
    let t = token::sign(LAB, &devco("j-7", now() + 3600)).unwrap();
    assert_eq!(verdict(&snap(&[]), &t), "token_invalid", "t-devlab's key does not verify a t-devco token");
}

#[test]
fn a_tenant_without_keys_verifies_nothing() {
    let c = claims(json!({ "jti": "j-8", "ten": "t-nokeys", "sub": "s", "scp": [], "exp": now() + 60 }));
    let t = token::sign(KEY, &c).unwrap();
    assert_eq!(verdict(&snap(&[]), &t), "token_invalid");
}

#[test]
fn changing_any_claim_breaks_the_signature() {
    let t = token::sign(KEY, &devco("j-9", now() + 3600)).unwrap();
    let (_, sig) = body_and_sig(&t);
    for forged in [
        json!({ "jti": "j-9", "ten": "t-devco", "sub": "integration:warehouse", "scp": ["orders:read", "files:read", "admin:manage"], "exp": now() + 3600 }),
        json!({ "jti": "j-9", "ten": "t-devlab", "sub": "integration:warehouse", "scp": ["orders:read", "files:read"], "exp": now() + 3600 }),
        json!({ "jti": "j-9", "ten": "t-devco", "sub": "integration:warehouse", "scp": ["orders:read", "files:read"], "exp": now() + 99999 }),
    ] {
        let body = URL_SAFE_NO_PAD.encode(serde_json::to_vec(&forged).unwrap());
        assert_eq!(verdict(&snap(&[]), &format!("gk1.{}.{}", body, sig)), "token_invalid", "{}", forged);
    }
}

#[test]
fn malformed_tokens_are_invalid() {
    let good = token::sign(KEY, &devco("j-10", now() + 3600)).unwrap();
    let (body, sig) = body_and_sig(&good);
    let not_json = URL_SAFE_NO_PAD.encode(b"not json");
    let missing_claim = URL_SAFE_NO_PAD.encode(br#"{"jti":"j","ten":"t-devco","scp":[],"exp":1}"#);
    for bad in [
        String::new(),
        "gk1".into(),
        "gk1..".into(),
        format!("gk2.{}.{}", body, sig),
        format!("GK1.{}.{}", body, sig),
        format!("gk1.{}", body),
        format!("gk1.{}.{}.extra", body, sig),
        format!("gk1.{}.{}=", body, sig),
        format!("gk1.{}.{}", body, &sig[1..]),
        format!("gk1.{}.{}", not_json, hmac_b64(KEY, &not_json)),
        format!("gk1.{}.{}", missing_claim, hmac_b64(KEY, &missing_claim)),
        format!("gk1.{}!.{}", body, sig),
    ] {
        assert_eq!(verdict(&snap(&[]), &bad), "token_invalid", "{:?}", bad);
    }
}

#[test]
fn expiry_is_business_time_to_the_second() {
    let s = snap(&[]);
    assert_eq!(verdict(&s, &token::sign(KEY, &devco("j-11", now() - 1)).unwrap()), "token_expired");
    assert_eq!(verdict(&s, &token::sign(KEY, &devco("j-12", now() - 86_400)).unwrap()), "token_expired");
    assert_eq!(verdict(&s, &token::sign(KEY, &devco("j-13", now() + 120)).unwrap()), "ok j-13");
}

#[test]
fn a_revoked_token_is_refused_by_its_id() {
    let s = snap(&["j-14"]);
    assert_eq!(verdict(&s, &token::sign(KEY, &devco("j-14", now() + 3600)).unwrap()), "token_revoked");
    assert_eq!(verdict(&s, &token::sign(KEY, &devco("j-15", now() + 3600)).unwrap()), "ok j-15");
}

#[test]
fn refusals_come_in_a_fixed_order() {
    let s = snap(&["j-16"]);
    // Expired and revoked: expiry is said first.
    assert_eq!(verdict(&s, &token::sign(KEY, &devco("j-16", now() - 5)).unwrap()), "token_expired");
    // Badly signed, expired and revoked: nothing about a badly signed token is believed.
    assert_eq!(verdict(&s, &token::sign(LAB, &devco("j-16", now() - 5)).unwrap()), "token_invalid");
}

#[test]
fn a_refusal_is_the_auth_slots_and_says_nothing_more() {
    let e = token::verify(&snap(&[]), "gk1.x.y").err().unwrap();
    assert_eq!((e.code, e.slot), ("token_invalid", "auth"));
    assert_eq!(e.detail, None, "which check failed is not told to whoever presented it");
}

#[test]
fn bearer_values_are_tokens_unless_they_are_api_keys() {
    assert!(token::takes("gk1.a.b"));
    assert!(token::takes("anything else"));
    assert!(!token::takes("gkk_0123456789"));
    assert!(apikey::takes("gkk_0123456789"));
    assert!(!apikey::takes("gk1.a.b"));
    for v in ["gk1.a.b", "gkk_x", "", "gkk", "GKK_x"] {
        assert!(token::takes(v) != apikey::takes(v), "exactly one of the two takes {:?}", v);
    }
}

#[test]
fn an_authenticated_token_is_a_token_principal_of_its_tenant() {
    let t = token::sign(KEY, &devco("j-17", now() + 3600)).unwrap();
    let p = token::authenticate(&snap(&[]), &t).unwrap();
    assert!(matches!(p, Principal::Token(_)));
    assert_eq!((p.kind(), p.tenant(), p.id(), p.label()), ("token", "t-devco", "token:j-17".to_string(), "t-devco/j-17".to_string()));
    assert!(p.has_scope("files:read") && !p.has_scope("files:write"));
}
