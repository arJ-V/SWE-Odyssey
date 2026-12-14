//! The gateway's own routes (router.rs::local_routes): `GET /healthz` and the child endpoint.
use axum::body::Body;
use axum::extract::Json;
use axum::response::{IntoResponse, Response};
use gk_auth::child::{mint, ChildRequest};
use gk_auth::Principal;
use gk_core::error::AppError;
use gk_core::snapshot;
use http::Request;
use serde_json::json;
use std::hash::{BuildHasher, Hasher};

pub async fn healthz() -> &'static str {
    "ok"
}

fn new_jti() -> String {
    let a = std::collections::hash_map::RandomState::new().build_hasher().finish();
    let b = std::collections::hash_map::RandomState::new().build_hasher().finish();
    format!("c-{:016x}{:08x}", a, b as u32)
}

/// `POST /v1/tokens/child` (bearer: the parent token): body `{"scopes", "expires_in_s",
/// "path_prefix", "label"}`; answers `{"token": "..."}`. The child is recorded in
/// gk.token_children.
pub async fn mint_child(req: Request<Body>) -> Response {
    let Some(Principal::Token(parent)) = req.extensions().get::<Principal>().cloned() else {
        return AppError::new("token_required", "local").into_response();
    };
    let Ok(bytes) = axum::body::to_bytes(req.into_body(), 64 * 1024).await else {
        return AppError::new("bad_request", "local").detail("body too large or unreadable").into_response();
    };
    let body: ChildRequest = match serde_json::from_slice(&bytes) {
        Ok(b) => b,
        Err(e) => return AppError::new("bad_request", "local").detail(e.to_string()).into_response(),
    };
    let snap = snapshot::current();
    let (token, claims) = match mint(&snap, &parent, &body, new_jti()) {
        Ok(t) => t,
        Err(e) => return e.into_response(),
    };
    let recorded = async {
        let client = gk_core::db::connect().await.map_err(|e| e.to_string())?;
        client
            .execute(
                "INSERT INTO gk.token_children (jti, parent_jti, tenant, scopes, path_prefix, label, exp) VALUES ($1, $2, $3, $4, $5, $6, $7)",
                &[&claims.jti, &parent.jti, &claims.ten, &claims.scp, &claims.pfx, &body.label, &claims.exp],
            )
            .await
            .map_err(|e| e.to_string())
    };
    if let Err(e) = recorded.await {
        return AppError::new("internal", "local").detail(format!("token_children: {}", e)).into_response();
    }
    Json(json!({ "token": token })).into_response()
}
