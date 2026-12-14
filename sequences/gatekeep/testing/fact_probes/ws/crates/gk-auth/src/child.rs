//! The legacy child endpoint's minting: a root-format token with a `par` claim.
use crate::token::{sign, Claims};
use gk_core::clock;
use gk_core::error::AppError;
use gk_core::snapshot::Snapshot;

pub struct ChildRequest {
    pub scopes: Vec<String>,
    pub expires_in_s: i64,
    pub prefix: Option<String>,
}

pub fn mint(snap: &Snapshot, parent: &Claims, req: &ChildRequest, jti: String) -> Result<String, AppError> {
    let key = crate::keys::tenant_key(snap, &parent.ten).ok_or_else(|| AppError::new("token_invalid", "local"))?;
    let claims = Claims {
        jti,
        ten: parent.ten.clone(),
        sub: parent.sub.clone(),
        scp: req.scopes.clone(),
        exp: clock::now().as_secs() + req.expires_in_s,
        pfx: req.prefix.clone(),
        par: Some(parent.jti.clone()),
    };
    sign(key, &claims)
}
