use base64::engine::general_purpose::STANDARD;
use base64::Engine;
use gk_core::error::AppError;
use gk_core::snapshot::Snapshot;
use sha2::{Digest, Sha256};

pub struct BasicHit {
    pub user: String,
    pub tenant: String,
    pub scopes: Vec<String>,
}

pub fn check(snap: &Snapshot, header: &str) -> Result<BasicHit, AppError> {
    let raw = STANDARD.decode(header.trim()).map_err(|_| AppError::new("basic_auth_failed", "auth"))?;
    let text = String::from_utf8(raw).map_err(|_| AppError::new("basic_auth_failed", "auth"))?;
    let (user, pass) = text.split_once(':').ok_or_else(|| AppError::new("basic_auth_failed", "auth"))?;
    let (tenant, hash, scopes) = snap.rows.basic_users.get(user).cloned().ok_or_else(|| AppError::new("basic_auth_failed", "auth"))?;
    let got: String = Sha256::digest(pass.as_bytes()).iter().map(|b| format!("{:02x}", b)).collect();
    if got != hash {
        return Err(AppError::new("basic_auth_failed", "auth"));
    }
    Ok(BasicHit { user: user.to_string(), tenant, scopes })
}
