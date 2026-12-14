//! Errors (ADR 0006). Handlers and slots return `AppError`; every code is an entry of
//! errors/taxonomy.toml (deployed with the config component). Only the trace slot renders an error
//! response, from the `ErrorReport` a slot leaves on its response, and only through `render`.
use axum::body::Body;
use axum::response::{IntoResponse, Response};
use http::{HeaderValue, StatusCode};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

/// One entry of errors/taxonomy.toml.
#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct TaxonomyEntry {
    pub status: u16,
    pub message: String,
    #[serde(default)]
    pub retry_after: bool,
    #[serde(default)]
    pub expose_detail: bool,
    #[serde(default)]
    pub www_authenticate: Option<String>,
}

#[derive(Debug, Clone, Deserialize, Serialize, Default)]
pub struct Taxonomy {
    #[serde(flatten)]
    pub codes: BTreeMap<String, TaxonomyEntry>,
}

fn entry(code: &str) -> TaxonomyEntry {
    crate::snapshot::current().rows.taxonomy.codes.get(code).cloned().unwrap_or(TaxonomyEntry {
        status: 500,
        message: "internal error".into(),
        retry_after: false,
        expose_detail: false,
        www_authenticate: None,
    })
}

/// The one error type handlers and slots return. `slot` names the slot (or handler) that refused;
/// `detail` is private unless the taxonomy entry has `expose_detail = true`.
#[derive(Debug, Clone)]
pub struct AppError {
    pub code: &'static str,
    pub detail: Option<String>,
    pub retry_after_s: Option<u64>,
    pub slot: &'static str,
}

impl AppError {
    pub fn new(code: &'static str, slot: &'static str) -> Self {
        AppError { code, detail: None, retry_after_s: None, slot }
    }
    pub fn detail(mut self, detail: impl Into<String>) -> Self {
        self.detail = Some(detail.into());
        self
    }
    pub fn retry_after(mut self, s: u64) -> Self {
        self.retry_after_s = Some(s);
        self
    }
}

impl std::fmt::Display for AppError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{} ({})", self.code, self.slot)
    }
}

impl std::error::Error for AppError {}

/// Left on a response by a slot that refused; the trace slot renders it.
#[derive(Debug, Clone)]
pub struct ErrorReport(pub AppError);

#[derive(Serialize)]
struct Rendered<'a> {
    error: RenderedInner<'a>,
}

#[derive(Serialize)]
struct RenderedInner<'a> {
    code: &'a str,
    message: &'a str,
    correlation_id: &'a str,
    #[serde(skip_serializing_if = "Option::is_none")]
    detail: Option<&'a str>,
}

/// `{"error": {"code", "message", "correlation_id"}}`, with the status, `Retry-After` and
/// `WWW-Authenticate` the code's entry asks for. Called by the trace slot only.
pub fn render(err: &AppError, correlation_id: &str) -> Response {
    let e = entry(err.code);
    let detail = if e.expose_detail { err.detail.as_deref() } else { None };
    let body = serde_json::to_vec(&Rendered { error: RenderedInner { code: err.code, message: &e.message, correlation_id, detail } })
        .unwrap_or_default();
    let mut resp = Response::new(Body::from(body));
    *resp.status_mut() = StatusCode::from_u16(e.status).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
    let headers = resp.headers_mut();
    headers.insert(http::header::CONTENT_TYPE, HeaderValue::from_static("application/json"));
    if e.retry_after {
        if let Some(Ok(v)) = err.retry_after_s.map(|s| HeaderValue::from_str(&s.to_string())) {
            headers.insert(http::header::RETRY_AFTER, v);
        }
    }
    if let Some(Ok(v)) = e.www_authenticate.as_deref().map(HeaderValue::from_str) {
        headers.insert(http::header::WWW_AUTHENTICATE, v);
    }
    resp
}

impl IntoResponse for AppError {
    fn into_response(self) -> Response {
        let mut resp = Response::new(Body::empty());
        resp.extensions_mut().insert(ErrorReport(self));
        resp
    }
}
