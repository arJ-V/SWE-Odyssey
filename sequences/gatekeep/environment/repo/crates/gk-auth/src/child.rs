//! Minting for the child endpoint, `POST /v1/tokens/child` (local.rs): a new root-format token
//! with a `par` claim naming the parent, signed with the tenant's key and recorded in
//! gk.token_children.
use crate::token::{sign, Claims};
use gk_core::clock;
use gk_core::error::AppError;
use gk_core::snapshot::Snapshot;
use serde::Deserialize;

#[derive(Debug, Clone, Deserialize)]
pub struct ChildRequest {
    #[serde(default)]
    pub scopes: Vec<String>,
    #[serde(default = "default_expiry")]
    pub expires_in_s: i64,
    #[serde(default)]
    pub path_prefix: Option<String>,
    #[serde(default)]
    pub label: Option<String>,
}

fn default_expiry() -> i64 {
    3600
}

pub fn mint(snap: &Snapshot, parent: &Claims, req: &ChildRequest, jti: String) -> Result<(String, Claims), AppError> {
    let key = crate::keys::tenant_key(snap, &parent.ten).ok_or_else(|| AppError::new("token_invalid", "local"))?;
    let claims = Claims {
        jti,
        ten: parent.ten.clone(),
        sub: req.label.clone().unwrap_or_else(|| parent.sub.clone()),
        scp: req.scopes.clone(),
        exp: clock::now().as_secs() + req.expires_in_s,
        pfx: req.path_prefix.clone(),
        par: Some(parent.jti.clone()),
    };
    let token = sign(key, &claims)?;
    Ok((token, claims))
}
