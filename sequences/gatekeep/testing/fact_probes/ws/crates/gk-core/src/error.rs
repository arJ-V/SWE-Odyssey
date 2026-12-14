use axum::body::Body;
use axum::response::{IntoResponse, Response};
use http::{HeaderValue, StatusCode};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::sync::OnceLock;

/// One entry of errors/taxonomy.toml.
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct TaxonomyEntry {
    pub status: u16,
    pub message: String,
    #[serde(default)]
    pub retry_after: bool,
    #[serde(default)]
    pub expose_detail: bool,
}

#[derive(Debug, Clone, Deserialize, Serialize, Default)]
pub struct Taxonomy {
    #[serde(flatten)]
    pub codes: BTreeMap<String, TaxonomyEntry>,
}

static TAXONOMY: OnceLock<Taxonomy> = OnceLock::new();

pub fn install_taxonomy(text: &str) -> Result<(), String> {
    let parsed: Taxonomy = toml::from_str(text).map_err(|e| e.to_string())?;
    TAXONOMY.set(parsed).map_err(|_| "taxonomy already installed".to_string())
}

fn entry(code: &str) -> TaxonomyEntry {
    TAXONOMY
        .get()
        .and_then(|t| t.codes.get(code).cloned())
        .unwrap_or(TaxonomyEntry { status: 500, message: "internal error".into(), retry_after: false, expose_detail: false })
}

/// The one error type handlers and slots return (ADR 0006).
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

/// What the trace slot reads to render the response; a request extension.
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

/// Rendering lives here and only here (H2-render).
pub fn render(err: &AppError, correlation_id: &str) -> Response {
    let e = entry(err.code);
    let detail = if e.expose_detail { err.detail.as_deref() } else { None };
    let body = serde_json::to_vec(&Rendered {
        error: RenderedInner { code: err.code, message: &e.message, correlation_id, detail },
    })
    .unwrap_or_default();
    let mut resp = Response::new(Body::from(body));
    *resp.status_mut() = StatusCode::from_u16(e.status).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
    resp.headers_mut().insert(http::header::CONTENT_TYPE, HeaderValue::from_static("application/json"));
    if e.retry_after {
        if let Some(s) = err.retry_after_s {
            if let Ok(v) = HeaderValue::from_str(&s.to_string()) {
                resp.headers_mut().insert(http::header::RETRY_AFTER, v);
            }
        }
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
