//! The console's HTTP surface: the JSON API under `/api/v1/` (api.rs; docs/console/api.md), the
//! HTML pages under `/ui/` (ui.rs), and `GET /healthz`.
//!
//! Authentication differs by surface. The API takes a console token as `Authorization: Bearer`
//! on every request and never reads cookies, so a page on another origin cannot make a browser
//! call it with someone's session. The pages take the session cookie (session.rs) and check the
//! CSRF field on every `POST`. Both resolve to an `Operator` (operators.rs), whose capabilities each
//! handler checks before it touches the database.
pub mod api;
pub mod html;
pub mod session;
pub mod ui;

use crate::error::ConsoleError;
use crate::operators::Operator;
use crate::App;
use axum::extract::{DefaultBodyLimit, FromRequestParts, Request};
use axum::middleware::{self, Next};
use axum::response::{IntoResponse, Redirect, Response};
use axum::routing::{get, post, put};
use axum::Router;
use http::request::Parts;
use std::sync::Arc;

/// Request bodies larger than this are refused (413) before a handler sees them.
pub const BODY_LIMIT: usize = 256 * 1024;

/// An operator authenticated by a bearer console token (the API).
pub struct ApiOperator(pub Operator);

impl FromRequestParts<Arc<App>> for ApiOperator {
    type Rejection = ConsoleError;

    async fn from_request_parts(parts: &mut Parts, app: &Arc<App>) -> Result<Self, Self::Rejection> {
        let header = parts.headers.get(http::header::AUTHORIZATION).and_then(|v| v.to_str().ok()).unwrap_or("");
        let Some(token) = header.strip_prefix("Bearer ").or_else(|| header.strip_prefix("bearer ")) else {
            return Err(ConsoleError::new("unauthorized").detail("send Authorization: Bearer <console token>"));
        };
        match app.operators.authenticate(token) {
            Some(op) => Ok(ApiOperator(op.clone())),
            None => Err(ConsoleError::new("unauthorized").detail("the console token is not an operator's")),
        }
    }
}

/// An operator signed in to the pages, with their session.
pub struct UiOperator {
    pub op: Operator,
    pub session: session::Session,
    pub session_id: String,
}

impl FromRequestParts<Arc<App>> for UiOperator {
    type Rejection = Response;

    async fn from_request_parts(parts: &mut Parts, app: &Arc<App>) -> Result<Self, Self::Rejection> {
        let cookies = parts.headers.get(http::header::COOKIE).and_then(|v| v.to_str().ok()).unwrap_or("");
        let found = session::cookie(cookies, session::COOKIE).and_then(|id| app.sessions.get(id).map(|s| (id.to_string(), s)));
        let Some((session_id, session)) = found else {
            return Err(Redirect::to("/ui/login").into_response());
        };
        // The operator is looked up again at every request: one removed from the operator file
        // (and the console restarted) has no session left, and capabilities are always current.
        match app.operators.by_name(&session.operator) {
            Some(op) => Ok(UiOperator { op: op.clone(), session, session_id }),
            None => Err(Redirect::to("/ui/login").into_response()),
        }
    }
}

impl UiOperator {
    /// Refuse a form whose `csrf` field is not this session's.
    pub fn check_csrf(&self, sent: &str) -> Result<(), ConsoleError> {
        if crate::random::constant_time_eq(sent, &self.session.csrf) {
            Ok(())
        } else {
            Err(ConsoleError::new("csrf"))
        }
    }
}

async fn healthz() -> &'static str {
    "ok"
}

async fn not_found(req: Request) -> Response {
    if req.uri().path().starts_with("/ui") {
        let body = html::page("Not found", None, "", html::p(&format!("No page at {}.", req.uri().path())));
        let mut resp = axum::response::Html(body).into_response();
        *resp.status_mut() = http::StatusCode::NOT_FOUND;
        return resp;
    }
    ConsoleError::new("route_not_found").detail(format!("{} {}", req.method(), req.uri().path())).into_response()
}

/// One line per request on stderr: method, path (never the query, which can hold a credential on
/// a mistyped call), status, real time taken.
async fn log_requests(req: Request, next: Next) -> Response {
    let started = gk_core::clock::real();
    let method = req.method().clone();
    let path = req.uri().path().to_string();
    let resp = next.run(req).await;
    if path != "/healthz" {
        eprintln!("gk-console: {} {} {} {}ms", method, path, resp.status().as_u16(), started.elapsed().as_millis());
    }
    resp
}

pub fn router(app: Arc<App>) -> Router {
    Router::new()
        .route("/healthz", get(healthz))
        .route("/", get(ui::home))
        // The JSON API (docs/console/api.md).
        .route("/api/v1/whoami", get(api::whoami))
        .route("/api/v1/tenants", get(api::tenants).post(api::create_tenant))
        .route("/api/v1/tenants/{id}", get(api::tenant).patch(api::update_tenant))
        .route("/api/v1/tenants/{id}/credentials", get(api::inventory))
        .route("/api/v1/tenants/{id}/settings", get(api::tenant_settings))
        .route("/api/v1/tenants/{id}/settings/{key}", get(api::setting).put(api::put_setting).delete(api::delete_setting))
        .route("/api/v1/tenants/{id}/changes", get(api::tenant_changes))
        .route("/api/v1/settings", get(api::all_settings))
        .route("/api/v1/settings/keys", get(api::setting_keys))
        .route("/api/v1/plans", get(api::plans))
        .route("/api/v1/plans/{plan}", get(api::plan))
        .route("/api/v1/plans/{plan}/scopes/{scope}", put(api::grant_scope).delete(api::withdraw_scope))
        .route("/api/v1/scopes", get(api::scopes))
        .route("/api/v1/credentials/{id}", get(api::credential))
        .route("/api/v1/credentials/{id}/revoke", post(api::revoke))
        .route("/api/v1/policies", get(api::policy_status))
        .route("/api/v1/policies/{layer}/{name}", get(api::policy_history))
        .route("/api/v1/policies/{layer}/{name}/source", get(api::policy_source))
        .route("/api/v1/changes", get(api::changes))
        .route("/api/v1/gateway", get(api::gateway))
        // The pages.
        .route("/ui/login", get(ui::login_page).post(ui::login))
        .route("/ui/logout", post(ui::logout))
        .route("/ui/tenants", get(ui::tenants).post(ui::create_tenant))
        .route("/ui/tenants/{id}", get(ui::tenant).post(ui::update_tenant))
        .route("/ui/tenants/{id}/credentials", get(ui::credentials))
        .route("/ui/tenants/{id}/settings", get(ui::tenant_settings).post(ui::write_setting))
        .route("/ui/credentials/revoke", post(ui::revoke))
        .route("/ui/settings", get(ui::settings_overview))
        .route("/ui/plans", get(ui::plans).post(ui::plan_scope))
        .route("/ui/policies", get(ui::policies))
        .route("/ui/policies/{layer}/{name}", get(ui::policy))
        .route("/ui/changes", get(ui::changes))
        .fallback(not_found)
        .layer(DefaultBodyLimit::max(BODY_LIMIT))
        .layer(middleware::from_fn(log_requests))
        .with_state(app)
}
