//! The admin listener's handlers (header `X-GK-Admin-Token`, the value of `GK_ADMIN_TOKEN`; with no
//! token configured the admin listener refuses everything).
use axum::body::Body;
use axum::extract::Json;
use axum::http::HeaderMap;
use axum::response::{IntoResponse, Response};
use gk_core::error::AppError;
use gk_core::{clock, metrics, snapshot};
use gk_limits::registry::Limiters;
use gk_policy::reload::CompiledPolicy;
use serde::Deserialize;
use serde_json::json;

fn authorized(h: &HeaderMap) -> Result<(), AppError> {
    let want = std::env::var("GK_ADMIN_TOKEN").unwrap_or_default();
    let got = h.get("x-gk-admin-token").and_then(|v| v.to_str().ok()).unwrap_or("");
    if want.is_empty() || got != want {
        return Err(AppError::new("admin_unauthorized", "admin"));
    }
    Ok(())
}

/// `POST /admin/reload`: rebuild the snapshot now; answers its generation.
pub async fn reload(h: HeaderMap) -> Response {
    if let Err(e) = authorized(&h) {
        return e.into_response();
    }
    match crate::listen::rebuild().await {
        Ok(g) => Json(json!({ "generation": g })).into_response(),
        Err(e) => AppError::new("reload_failed", "admin").detail(e).into_response(),
    }
}

/// `GET /admin/snapshot`: the generation, each policy bundle's version and the limiter instances.
pub async fn snapshot(h: HeaderMap) -> Response {
    if let Err(e) = authorized(&h) {
        return e.into_response();
    }
    let snap = snapshot::current();
    let policy = snap.part::<CompiledPolicy>("policy").unwrap_or_default();
    let bundles: Vec<_> = policy.bundles().map(|b| json!({ "layer": b.layer, "name": b.name, "version": b.version })).collect();
    let limiters: Vec<_> = snap
        .part::<Limiters>("limits")
        .map(|l| l.instances.iter().map(|i| json!({ "name": i.limiter.name(), "kind": i.limiter.kind() })).collect())
        .unwrap_or_default();
    Json(json!({
        "generation": snap.generation,
        "routes": snap.routes.len(),
        "bundles": bundles,
        "limiters": limiters,
    }))
    .into_response()
}

pub async fn show_clock(h: HeaderMap) -> Response {
    if let Err(e) = authorized(&h) {
        return e.into_response();
    }
    Json(json!({ "now": clock::format_rfc3339(clock::now()), "manual": clock::is_manual() })).into_response()
}

#[derive(Deserialize)]
pub struct Advance {
    #[serde(default)]
    advance_s: Option<u64>,
    #[serde(default)]
    advance: Option<String>,
}

/// `POST /admin/clock` with `{"advance": "90s"}` or `{"advance_s": 90}`: move the manual clock.
pub async fn advance_clock(h: HeaderMap, Json(a): Json<Advance>) -> Response {
    if let Err(e) = authorized(&h) {
        return e.into_response();
    }
    let step = match (a.advance_s, a.advance.as_deref()) {
        (Some(s), _) => Some(std::time::Duration::from_secs(s)),
        (None, Some(text)) => clock::parse_duration(text),
        (None, None) => None,
    };
    let Some(step) = step else {
        return AppError::new("bad_request", "admin").detail("advance: a duration such as 90s, 15m, 2h").into_response();
    };
    match clock::advance(step) {
        Ok(now) => Json(json!({ "now": clock::format_rfc3339(now) })).into_response(),
        Err(why) => AppError::new("clock_not_manual", "admin").detail(why).into_response(),
    }
}

pub async fn metrics(h: HeaderMap) -> Response {
    if let Err(e) = authorized(&h) {
        return e.into_response();
    }
    Response::new(Body::from(metrics::exposition()))
}

pub async fn not_found() -> Response {
    AppError::new("route_not_found", "admin").into_response()
}
