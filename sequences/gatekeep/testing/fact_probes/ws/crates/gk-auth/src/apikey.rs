use gk_core::error::AppError;
use gk_core::snapshot::Snapshot;
use sha2::{Digest, Sha256};

pub struct KeyHit {
    pub tenant: String,
    pub name: String,
    pub scopes: Vec<String>,
}

pub fn lookup(snap: &Snapshot, presented: &str) -> Result<KeyHit, AppError> {
    let hash = Sha256::digest(presented.as_bytes());
    let hex: String = hash.iter().map(|b| format!("{:02x}", b)).collect();
    let (tenant, name, scopes) = snap.rows.api_keys.get(&hex).cloned().ok_or_else(|| AppError::new("key_invalid", "auth"))?;
    Ok(KeyHit { tenant, name, scopes })
}
