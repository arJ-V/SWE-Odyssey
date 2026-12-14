//! The proxy: builds the upstream request (C3) and streams the response back.
use axum::body::Body;
use axum::response::{IntoResponse, Response};
use gk_auth::Principal;
use gk_core::body::Hook;
use gk_core::error::AppError;
use gk_core::ext::{RouteMatch, TenantCtx, TraceCtx};
use gk_core::{audit, snapshot};
use http::{HeaderName, HeaderValue, Request, Uri};
use hyper_util::client::legacy::connect::HttpConnector;
use hyper_util::client::legacy::Client;
use hyper_util::rt::TokioExecutor;
use std::sync::OnceLock;
use std::time::Duration;

#[derive(Default)]
pub struct CompletionHooks(pub Vec<Hook>);

impl Clone for CompletionHooks {
    fn clone(&self) -> Self {
        CompletionHooks(Vec::new())
    }
}

type HttpClient = Client<HttpConnector, Body>;

fn client() -> &'static HttpClient {
    static C: OnceLock<HttpClient> = OnceLock::new();
    C.get_or_init(|| {
        let mut http = HttpConnector::new();
        http.set_connect_timeout(Some(Duration::from_secs(2)));
        http.set_nodelay(true);
        Client::builder(TokioExecutor::new()).pool_idle_timeout(Duration::from_secs(30)).build(http)
    })
}

pub async fn forward(req: Request<Body>) -> Response {
    let snap = snapshot::current();
    let Some(route) = req.extensions().get::<RouteMatch>().cloned() else {
        return AppError::new("route_not_found", "proxy").into_response();
    };
    let Some(up) = snap.upstreams.get(route.upstream.as_ref()).cloned() else {
        return AppError::new("upstream_unknown", "proxy").into_response();
    };
    let correlation = req.extensions().get::<TraceCtx>().map(|t| t.correlation_id.clone()).unwrap_or_default();
    let tenant = req.extensions().get::<TenantCtx>().map(|t| t.tenant.clone());
    let principal = req.extensions().get::<Principal>().map(|p| p.actor());
    let (mut parts, body) = req.into_parts();
    let pq = parts.uri.path_and_query().map(|p| p.as_str().to_string()).unwrap_or_else(|| "/".into());
    let uri: Uri = match format!("http://{}{}", up.connect, pq).parse() {
        Ok(u) => u,
        Err(_) => return AppError::new("path_not_canonical", "proxy").into_response(),
    };
    parts.uri = uri;
    let strip: Vec<HeaderName> = parts.headers.keys().filter(|k| k.as_str().starts_with("x-gk-")).cloned().collect();
    for k in strip {
        parts.headers.remove(&k);
    }
    parts.headers.insert(http::header::HOST, HeaderValue::from_str(&up.authority).unwrap_or(HeaderValue::from_static("upstream")));
    if let Some(t) = &tenant {
        if let Ok(v) = HeaderValue::from_str(t) {
            parts.headers.insert("x-gk-tenant", v);
        }
    }
    if let Some(p) = &principal {
        if let Ok(v) = HeaderValue::from_str(p) {
            parts.headers.insert("x-gk-principal", v);
        }
    }
    if let Ok(v) = HeaderValue::from_str(&correlation) {
        parts.headers.insert("x-gk-correlation", v);
    }
    let upstream_req = Request::from_parts(parts, body);
    let timeout = Duration::from_millis(up.timeout_ms);
    match tokio::time::timeout(timeout, client().request(upstream_req)).await {
        Ok(Ok(resp)) => {
            let allowed = &snap.rows.headers.pass_response;
            let (mut p, b) = resp.into_parts();
            let drop_keys: Vec<HeaderName> = p.headers.keys().filter(|k| !allowed.iter().any(|a| a.eq_ignore_ascii_case(k.as_str()))).cloned().collect();
            for k in drop_keys {
                p.headers.remove(&k);
            }
            Response::from_parts(p, Body::new(b))
        }
        Ok(Err(e)) => {
            audit::emit(audit::upstream_failure(&up.name, &route.route_id, tenant, &correlation, &e.to_string()));
            AppError::new("upstream_failed", "proxy").detail(e.to_string()).into_response()
        }
        Err(_) => {
            audit::emit(audit::upstream_failure(&up.name, &route.route_id, tenant, &correlation, "timeout"));
            AppError::new("upstream_timeout", "proxy").into_response()
        }
    }
}
