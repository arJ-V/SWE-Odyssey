//! Root tokens: `gk1.<base64url(claims)>.<base64url(hmac)>`, HMAC-SHA256 over `gk1.` and the
//! claims' text, keyed by the tenant's active token key (gk.token_keys); verified with any of the
//! tenant's keys that still verify (keys.rs). Expiry is business time (`clock::now()`, ADR 0007).
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use base64::Engine;
use gk_core::clock;
use gk_core::error::AppError;
use gk_core::snapshot::Snapshot;
use hmac::{Hmac, Mac};
use serde::{Deserialize, Serialize};
use sha2::Sha256;

type HmacSha256 = Hmac<Sha256>;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Claims {
    /// Token id; revocation and limits use it.
    pub jti: String,
    /// Tenant.
    pub ten: String,
    /// Subject: who the token was issued to (an integration, a staff member, a service).
    pub sub: String,
    /// Scopes, fixed at issue.
    pub scp: Vec<String>,
    /// Expiry, Unix seconds.
    pub exp: i64,
    /// Path prefix the token is limited to.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pfx: Option<String>,
    /// Parent token id: set on children minted by the legacy child endpoint.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub par: Option<String>,
}

fn mac(key: &[u8], body: &str) -> Result<HmacSha256, AppError> {
    let mut mac = HmacSha256::new_from_slice(key).map_err(|_| AppError::new("internal", "auth"))?;
    mac.update(b"gk1.");
    mac.update(body.as_bytes());
    Ok(mac)
}

pub fn sign(key: &[u8], claims: &Claims) -> Result<String, AppError> {
    let body = serde_json::to_vec(claims).map_err(|_| AppError::new("internal", "auth"))?;
    let b = URL_SAFE_NO_PAD.encode(body);
    let sig = URL_SAFE_NO_PAD.encode(mac(key, &b)?.finalize().into_bytes());
    Ok(format!("gk1.{}.{}", b, sig))
}

/// The claims of a well-formed, correctly signed, unexpired and unrevoked root-format token.
pub fn verify(snap: &Snapshot, token: &str) -> Result<Claims, AppError> {
    let mut parts = token.split('.');
    let (Some("gk1"), Some(b), Some(sig), None) = (parts.next(), parts.next(), parts.next(), parts.next()) else {
        return Err(AppError::new("token_invalid", "auth"));
    };
    let body = URL_SAFE_NO_PAD.decode(b).map_err(|_| AppError::new("token_invalid", "auth"))?;
    let claims: Claims = serde_json::from_slice(&body).map_err(|_| AppError::new("token_invalid", "auth"))?;
    let want = URL_SAFE_NO_PAD.decode(sig).map_err(|_| AppError::new("token_invalid", "auth"))?;
    let mut verified = false;
    for key in crate::keys::verify_keys(snap, &claims.ten) {
        if mac(key, b)?.verify_slice(&want).is_ok() {
            verified = true;
            break;
        }
    }
    if !verified {
        return Err(AppError::new("token_invalid", "auth"));
    }
    if claims.exp <= clock::now().as_secs() {
        return Err(AppError::new("token_expired", "auth"));
    }
    if snap.rows.revoked.contains(&claims.jti) {
        return Err(AppError::new("token_revoked", "auth"));
    }
    Ok(claims)
}

/// Every bearer value that is not an API key is checked as a token.
pub fn takes(presented: &str) -> bool {
    !presented.starts_with(crate::apikey::PREFIX)
}

pub fn authenticate(snap: &Snapshot, presented: &str) -> Result<crate::Principal, AppError> {
    verify(snap, presented).map(crate::Principal::Token)
}
