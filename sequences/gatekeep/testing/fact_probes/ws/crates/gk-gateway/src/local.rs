use axum::extract::Json;
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use gk_auth::child::{mint, ChildRequest};
use gk_auth::Principal;
use gk_core::error::AppError;
use gk_core::snapshot;
use serde::Deserialize;
use std::sync::atomic::{AtomicU64, Ordering};

pub async fn healthz() -> &'static str {
    "ok"
}

#[derive(Deserialize)]
pub struct ChildBody {
    scopes: Vec<String>,
    expires_in_s: i64,
    #[serde(default)]
    prefix: Option<String>,
}

static CHILD_SEQ: AtomicU64 = AtomicU64::new(1);

pub async fn mint_child(principal: Option<axum::Extension<Principal>>, Json(body): Json<ChildBody>) -> Response {
    let Some(axum::Extension(Principal::Token(parent))) = principal else {
        return AppError::new("token_required", "local").into_response();
    };
    let snap = snapshot::current();
    let req = ChildRequest { scopes: body.scopes, expires_in_s: body.expires_in_s, prefix: body.prefix };
    let jti = format!("c{:08}", CHILD_SEQ.fetch_add(1, Ordering::Relaxed));
    match mint(&snap, &parent, &req, jti) {
        Ok(token) => (StatusCode::CREATED, Json(serde_json::json!({ "token": token }))).into_response(),
        Err(e) => e.into_response(),
    }
}
