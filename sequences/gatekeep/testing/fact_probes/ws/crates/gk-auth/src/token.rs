//! gk1 tokens: `gk1.<base64url(claims)>.<base64url(hmac)>`, keyed by the tenant's token key.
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
    pub jti: String,
    pub ten: String,
    pub sub: String,
    pub scp: Vec<String>,
    pub exp: i64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pfx: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub par: Option<String>,
}

pub fn sign(key: &[u8], claims: &Claims) -> Result<String, AppError> {
    let body = serde_json::to_vec(claims).map_err(|_| AppError::new("internal", "auth"))?;
    let b = URL_SAFE_NO_PAD.encode(body);
    let mut mac = HmacSha256::new_from_slice(key).map_err(|_| AppError::new("internal", "auth"))?;
    mac.update(b"gk1.");
    mac.update(b.as_bytes());
    let sig = URL_SAFE_NO_PAD.encode(mac.finalize().into_bytes());
    Ok(format!("gk1.{}.{}", b, sig))
}

pub fn peek_tenant(token: &str) -> Option<String> {
    let mut parts = token.split('.');
    if parts.next()? != "gk1" {
        return None;
    }
    let body = URL_SAFE_NO_PAD.decode(parts.next()?).ok()?;
    let c: Claims = serde_json::from_slice(&body).ok()?;
    Some(c.ten)
}

pub fn verify(snap: &Snapshot, token: &str) -> Result<Claims, AppError> {
    let mut parts = token.split('.');
    let (Some("gk1"), Some(b), Some(sig), None) = (parts.next(), parts.next(), parts.next(), parts.next()) else {
        return Err(AppError::new("token_invalid", "auth"));
    };
    let body = URL_SAFE_NO_PAD.decode(b).map_err(|_| AppError::new("token_invalid", "auth"))?;
    let claims: Claims = serde_json::from_slice(&body).map_err(|_| AppError::new("token_invalid", "auth"))?;
    let key = crate::keys::tenant_key(snap, &claims.ten).ok_or_else(|| AppError::new("token_invalid", "auth"))?;
    let mut mac = HmacSha256::new_from_slice(key).map_err(|_| AppError::new("internal", "auth"))?;
    mac.update(b"gk1.");
    mac.update(b.as_bytes());
    let want = URL_SAFE_NO_PAD.decode(sig).map_err(|_| AppError::new("token_invalid", "auth"))?;
    mac.verify_slice(&want).map_err(|_| AppError::new("token_invalid", "auth"))?;
    if claims.exp <= clock::now().as_secs() {
        return Err(AppError::new("token_expired", "auth"));
    }
    if snap.rows.revoked.iter().any(|j| j == &claims.jti) {
        return Err(AppError::new("token_revoked", "auth"));
    }
    Ok(claims)
}
