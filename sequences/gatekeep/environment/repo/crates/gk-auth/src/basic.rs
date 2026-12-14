//! Legacy HTTP Basic logins of the partners' report bots (gk.legacy_basic_users; runbook
//! partner-onboarding.md). The password is stored as SHA-256 over `<salt>:<password>`.
use base64::engine::general_purpose::STANDARD;
use base64::Engine;
use crate::Principal;
use gk_core::error::AppError;
use gk_core::snapshot::Snapshot;
use sha2::{Digest, Sha256};

pub struct BasicHit {
    pub login: String,
    pub tenant: String,
    pub scopes: Vec<String>,
}

pub fn check(snap: &Snapshot, encoded: &str) -> Result<BasicHit, AppError> {
    let fail = || AppError::new("basic_auth_failed", "auth");
    let raw = STANDARD.decode(encoded.trim()).map_err(|_| fail())?;
    let text = String::from_utf8(raw).map_err(|_| fail())?;
    let (login, password) = text.split_once(':').ok_or_else(fail)?;
    let row = snap.rows.basic_users.get(login).ok_or_else(fail)?;
    let got: String = Sha256::digest(format!("{}:{}", row.salt, password).as_bytes()).iter().map(|b| format!("{:02x}", b)).collect();
    if got != row.password_hash {
        return Err(fail());
    }
    Ok(BasicHit { login: login.to_string(), tenant: row.tenant.clone(), scopes: row.scopes.clone() })
}

pub fn takes(_presented: &str) -> bool {
    true
}

pub fn authenticate(snap: &Snapshot, encoded: &str) -> Result<Principal, AppError> {
    let hit = check(snap, encoded)?;
    Ok(Principal::Basic { tenant: hit.tenant, login: hit.login, scopes: hit.scopes })
}
