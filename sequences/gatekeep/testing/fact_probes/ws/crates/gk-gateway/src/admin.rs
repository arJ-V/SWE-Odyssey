//! The admin listener: reload, snapshot, clock, metrics.
use axum::extract::Json;
use axum::http::{HeaderMap, StatusCode};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::Router;
use gk_core::{clock, metrics, snapshot};
use gk_policy::reload::CompiledPolicy;
use serde::Deserialize;
use serde_json::json;

fn authorized(h: &HeaderMap) -> bool {
    let want = std::env::var("GK_ADMIN_TOKEN").unwrap_or_default();
    !want.is_empty() && h.get("x-gk-admin-token").and_then(|v| v.to_str().ok()) == Some(want.as_str())
}

pub fn routes() -> Router {
    Router::new()
        .route("/admin/reload", post(reload))
        .route("/admin/snapshot", get(show_snapshot))
        .route("/admin/clock", get(show_clock).post(set_clock))
        .route("/admin/metrics", get(show_metrics))
}

async fn reload(h: HeaderMap) -> Response {
    if !authorized(&h) {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    match crate::listen::rebuild().await {
        Ok(g) => Json(json!({ "generation": g })).into_response(),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, e).into_response(),
    }
}

async fn show_snapshot(h: HeaderMap) -> Response {
    if !authorized(&h) {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    let snap = snapshot::current();
    let policy = snap.part::<CompiledPolicy>("policy").unwrap_or_default();
    let bundles: Vec<_> = policy.versions.iter().map(|(k, v)| json!({ "bundle": k, "version": v })).collect();
    Json(json!({ "generation": snap.generation, "bundles": bundles, "errors": policy.errors })).into_response()
}

async fn show_clock(h: HeaderMap) -> Response {
    if !authorized(&h) {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    Json(json!({ "now": clock::format_rfc3339(clock::now()), "manual": clock::is_manual() })).into_response()
}

#[derive(Deserialize)]
struct Advance {
    advance_s: u64,
}

async fn set_clock(h: HeaderMap, Json(a): Json<Advance>) -> Response {
    if !authorized(&h) {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    match clock::advance(std::time::Duration::from_secs(a.advance_s)) {
        Ok(now) => Json(json!({ "now": clock::format_rfc3339(now) })).into_response(),
        Err(e) => (StatusCode::CONFLICT, e).into_response(),
    }
}

async fn show_metrics(h: HeaderMap) -> Response {
    if !authorized(&h) {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    metrics::render().into_response()
}
