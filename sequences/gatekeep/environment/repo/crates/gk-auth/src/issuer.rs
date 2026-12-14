//! Issuance of root tokens to clients (ADR 0014): the OAuth 2.0 client-credentials grant behind the
//! gateway's local route `POST /oauth/token` (crates/gk-gateway/src/oauth.rs).
//!
//! A client is an API key (client.rs). It is issued a root token of its own tenant:
//!
//! - **scopes** frozen at issue: the key's scopes that the tenant's plan grants at that moment and
//!   the catalog lists (scopes.rs), all of them or the ones the request names;
//! - **lifetime** at most an hour (grant.rs, `LIFETIMES`);
//! - **signed** with the tenant's active key, and only once the gateway's snapshot verifies with
//!   that key (keyring.rs);
//! - **recorded** in `gk.tokens` like every root token, with `sub = client:<key name>`, so the
//!   console lists it and `gatectl credentials revoke` revokes it.
//!
//! The issuer reads and decides; it does no I/O. The gateway's handler reads the key's row, the
//! tenant's plan and its scopes, and the tenant's keys in one database transaction, calls `issue`,
//! and writes the `TokenRecord` in the same transaction before it answers.
pub mod client;
pub mod grant;
pub mod keyring;
pub mod params;
pub mod scopes;

pub use client::Client;
pub use grant::{Grant, Lifetimes, GRANT_TYPE, LIFETIMES};
pub use keyring::{KeyRing, KeyState, TokenKey};
pub use params::{Media, Params};
pub use scopes::Entitlement;

use crate::token::{self, Claims};
use gk_core::error::AppError;
use gk_core::snapshot::Snapshot;
use serde::Serialize;

/// What the issuer reads at the moment of issue. Everything but the scope catalog and the keys the
/// gateway has loaded (both from the snapshot) comes from the issuing transaction.
#[derive(Debug, Clone)]
pub struct AtIssue<'a> {
    /// The client, confirmed against its key's row (`Client::confirmed`).
    pub client: &'a Client,
    /// The tenant's plan now (`gk.tenants.plan`).
    pub plan: &'a str,
    /// What that plan grants now (`gk.plan_scopes`).
    pub plan_scopes: &'a [String],
    /// The tenant's keys now (`gk.token_keys`).
    pub keys: &'a KeyRing,
    /// Business time, Unix seconds (`clock::now()`, ADR 0007).
    pub now: i64,
}

/// An issued token, before it is recorded.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Issued {
    pub token: String,
    pub claims: Claims,
    /// The key that signed it and the plan it was issued under (never sent to the client; for the
    /// gateway's log).
    pub kid: String,
    pub plan: String,
    pub issued_at: i64,
}

/// The row of `gk.tokens` an issue writes: the record of issue and, later, of revocation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TokenRecord {
    pub jti: String,
    pub tenant: String,
    pub sub: String,
    pub scopes: Vec<String>,
    pub issued_at: i64,
    pub exp: i64,
}

/// The success response (RFC 6749 section 5.1). Sent with `Cache-Control: no-store`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct TokenResponse {
    pub access_token: String,
    pub token_type: &'static str,
    pub expires_in: i64,
    pub scope: String,
}

impl Issued {
    pub fn record(&self) -> TokenRecord {
        TokenRecord {
            jti: self.claims.jti.clone(),
            tenant: self.claims.ten.clone(),
            sub: self.claims.sub.clone(),
            scopes: self.claims.scp.clone(),
            issued_at: self.issued_at,
            exp: self.claims.exp,
        }
    }

    pub fn response(&self) -> TokenResponse {
        TokenResponse {
            access_token: self.token.clone(),
            token_type: "Bearer",
            expires_in: self.claims.exp - self.issued_at,
            scope: scopes::format(&self.claims.scp),
        }
    }
}

/// A token id from fresh random bytes: `t-` and 24 hex digits, the form `gatectl token mint` gives.
pub fn new_jti(random: &[u8]) -> Result<String, AppError> {
    if random.len() < 12 {
        return Err(AppError::new("internal", "oauth").detail("token id: fewer than 12 random bytes"));
    }
    Ok(format!("t-{}", random[..12].iter().map(|b| format!("{:02x}", b)).collect::<String>()))
}

/// Issue a root token for `grant` to the client of `at`, or say why not.
pub fn issue(snap: &Snapshot, at: &AtIssue<'_>, grant: &Grant, jti: String) -> Result<Issued, AppError> {
    let client = at.client;
    if at.keys.tenant() != client.tenant {
        return Err(AppError::new("internal", "oauth").detail(format!("keys of {} read for a client of {}", at.keys.tenant(), client.tenant)));
    }
    grant.check_client(client)?;
    let scp = Entitlement::new(&client.scopes, at.plan_scopes, &snap.rows.scopes).grant(grant.scopes.as_deref())?;
    let loaded: Vec<&[u8]> = crate::keys::verify_keys(snap, &client.tenant).collect();
    let key = at.keys.signer(&loaded)?;
    let claims = Claims { jti, ten: client.tenant.clone(), sub: client.subject(), scp, exp: at.now + grant.lifetime_s, pfx: None, par: None };
    let token = token::sign(&key.secret, &claims)?;
    Ok(Issued { token, claims, kid: key.kid.clone(), plan: at.plan.to_string(), issued_at: at.now })
}

#[cfg(test)]
mod tests {
    use super::*;
    use gk_core::config::ConfigRows;

    const NOW: i64 = 1_772_442_000;

    fn v(xs: &[&str]) -> Vec<String> {
        xs.iter().map(|s| s.to_string()).collect()
    }

    fn ring(rows: &[(&str, u8, bool)]) -> KeyRing {
        KeyRing::new("t-devco", rows.iter().map(|(kid, b, active)| (kid.to_string(), vec![*b; 32], *active, false))).expect("ring")
    }

    fn snapshot(ring: &KeyRing) -> Snapshot {
        let mut rows = ConfigRows::default();
        rows.scopes = ["orders:read", "orders:write", "invoices:read", "files:read", "support:read"].iter().map(|s| s.to_string()).collect();
        if let Some(k) = ring.signing() {
            rows.token_keys.insert("t-devco".into(), k.secret.clone());
        }
        rows.verify_keys.insert("t-devco".into(), ring.verify_set());
        Snapshot::from_rows(1, rows)
    }

    fn client() -> Client {
        Client { tenant: "t-devco".into(), name: "erp".into(), scopes: v(&["orders:read", "orders:write", "support:read"]) }
    }

    fn grant() -> Grant {
        Grant { scopes: None, lifetime_s: 3600, client_id: None }
    }

    #[test]
    fn jti_is_t_and_24_hex() {
        assert_eq!(new_jti(&[0xab; 16]).ok(), Some(format!("t-{}", "ab".repeat(12))));
        assert!(new_jti(&[1; 11]).is_err());
    }

    #[test]
    fn an_issue_freezes_the_plans_scopes_and_signs_with_the_active_key() {
        let keys = ring(&[("k2", 2, true), ("k1", 1, false)]);
        let snap = snapshot(&keys);
        let plan = v(&["orders:read", "orders:write", "invoices:read", "files:read"]);
        let c = client();
        let at = AtIssue { client: &c, plan: "core", plan_scopes: &plan, keys: &keys, now: NOW };
        let issued = issue(&snap, &at, &grant(), "t-0001".into()).expect("issued");
        assert_eq!(issued.claims.scp, v(&["orders:read", "orders:write"]), "support:read is on the key but not in pro");
        assert_eq!(issued.claims.sub, "client:erp");
        assert_eq!(issued.claims.exp, NOW + 3600);
        assert_eq!((issued.claims.pfx.clone(), issued.claims.par.clone()), (None, None));
        assert_eq!((issued.kid.as_str(), issued.plan.as_str()), ("k2", "core"));
        assert_eq!(keys.signed_by(&issued.token).map(|k| k.kid.as_str()), Some("k2"));
        let r = issued.record();
        assert_eq!((r.jti.as_str(), r.tenant.as_str(), r.issued_at, r.exp), ("t-0001", "t-devco", NOW, NOW + 3600));
        let resp = issued.response();
        assert_eq!((resp.token_type, resp.expires_in, resp.scope.as_str()), ("Bearer", 3600, "orders:read orders:write"));
    }

    #[test]
    fn the_response_never_carries_the_key_id() {
        let keys = ring(&[("k2", 2, true)]);
        let snap = snapshot(&keys);
        let plan = v(&["orders:read"]);
        let c = client();
        let at = AtIssue { client: &c, plan: "core", plan_scopes: &plan, keys: &keys, now: NOW };
        let issued = issue(&snap, &at, &grant(), "t-0002".into()).expect("issued");
        let body = serde_json::to_string(&issued.response()).unwrap_or_default();
        assert!(!body.contains("k2") && !body.contains("kid"), "{}", body);
        assert!(body.contains("\"token_type\":\"Bearer\""), "{}", body);
    }

    #[test]
    fn keys_of_another_tenant_are_refused() {
        let keys = KeyRing::new("t-devlab", vec![("k1".to_string(), vec![1u8; 32], true, false)]).expect("ring");
        let snap = snapshot(&keys);
        let c = client();
        let at = AtIssue { client: &c, plan: "core", plan_scopes: &[], keys: &keys, now: NOW };
        assert_eq!(issue(&snap, &at, &grant(), "t-3".into()).err().map(|e| e.code), Some("internal"));
    }

    #[test]
    fn a_rotation_the_gateway_has_not_loaded_issues_nothing() {
        let before = ring(&[("k1", 1, true)]);
        let snap = snapshot(&before);
        let after = before.rotate("k2", vec![2u8; 32]).expect("rotated");
        let plan = v(&["orders:read"]);
        let c = client();
        let at = AtIssue { client: &c, plan: "core", plan_scopes: &plan, keys: &after, now: NOW };
        assert_eq!(issue(&snap, &at, &grant(), "t-4".into()).err().map(|e| e.code), Some("internal"));
        let reloaded = snapshot(&after);
        let issued = issue(&reloaded, &at, &grant(), "t-5".into()).expect("issued once loaded");
        assert_eq!(issued.kid, "k2");
    }

    #[test]
    fn a_client_id_naming_another_key_is_refused_before_anything_is_signed() {
        let keys = ring(&[("k1", 1, true)]);
        let snap = snapshot(&keys);
        let plan = v(&["orders:read"]);
        let c = client();
        let at = AtIssue { client: &c, plan: "core", plan_scopes: &plan, keys: &keys, now: NOW };
        let g = Grant { client_id: Some("t-devco/reporting".into()), ..grant() };
        assert_eq!(issue(&snap, &at, &g, "t-6".into()).err().map(|e| e.code), Some("bad_request"));
    }
}
