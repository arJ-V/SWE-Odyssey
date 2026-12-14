//! API keys: `gkk_<random>`, presented as a bearer credential, stored as the SHA-256 of the key
//! (gk.api_keys). A key has a tenant, a name and the scopes it was created with.
use gk_core::config::ApiKeyRow;
use gk_core::error::AppError;
use gk_core::snapshot::Snapshot;
use crate::Principal;
use sha2::{Digest, Sha256};

pub const PREFIX: &str = "gkk_";

pub fn hash(presented: &str) -> String {
    Sha256::digest(presented.as_bytes()).iter().map(|b| format!("{:02x}", b)).collect()
}

pub fn lookup(snap: &Snapshot, presented: &str) -> Result<ApiKeyRow, AppError> {
    if !presented.starts_with(PREFIX) {
        return Err(AppError::new("key_invalid", "auth"));
    }
    snap.rows.api_keys.get(&hash(presented)).cloned().ok_or_else(|| AppError::new("key_invalid", "auth"))
}

/// Bearer values that are API keys.
pub fn takes(presented: &str) -> bool {
    presented.starts_with(PREFIX)
}

pub fn authenticate(snap: &Snapshot, presented: &str) -> Result<Principal, AppError> {
    let row = lookup(snap, presented)?;
    Ok(Principal::Key { tenant: row.tenant, name: row.name, scopes: row.scopes })
}
