//! The proxy (the last slot): builds the upstream request under the header contract (ADR 0008) and
//! streams the upstream's response back.
use axum::body::Body;
use axum::response::{IntoResponse, Response};
use gk_auth::Principal;
use gk_core::error::AppError;
use gk_core::ext::{RouteMatch, TenantCtx, TraceCtx};
use gk_core::{audit, metrics, snapshot};
use http::{HeaderName, HeaderValue, Request, Uri};
use hyper_util::client::legacy::connect::HttpConnector;
use hyper_util::client::legacy::Client;
use hyper_util::rt::TokioExecutor;
use std::sync::OnceLock;
use std::time::Duration;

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
    let Some(route) = req.extensions().get::<RouteMatch>().cloned().filter(|r| !r.local) else {
        return AppError::new("route_not_found", "proxy").into_response();
    };
    let Some(up) = snap.upstreams.get(&route.route.upstream).cloned() else {
        return AppError::new("upstream_unknown", "proxy").detail(route.route.upstream.clone()).into_response();
    };
    let correlation = req.extensions().get::<TraceCtx>().map(|t| t.correlation_id.clone()).unwrap_or_default();
    let tenant = req.extensions().get::<TenantCtx>().map(|t| t.tenant.clone());
    let principal = req.extensions().get::<Principal>().map(|p| p.id());
    let (mut parts, body) = req.into_parts();
    let target = parts.uri.path_and_query().map(|p| p.as_str().to_string()).unwrap_or_else(|| "/".into());
    let uri: Uri = match format!("http://{}{}", up.connect, target).parse() {
        Ok(u) => u,
        Err(_) => return AppError::new("bad_request", "proxy").detail("request target").into_response(),
    };
    parts.uri = uri;
    let inbound: Vec<HeaderName> = parts.headers.keys().filter(|k| k.as_str().starts_with("x-gk-")).cloned().collect();
    for k in inbound {
        parts.headers.remove(&k);
    }
    parts.headers.remove(http::header::AUTHORIZATION);
    if let Ok(v) = HeaderValue::from_str(&up.authority) {
        parts.headers.insert(http::header::HOST, v);
    }
    let set = |headers: &mut http::HeaderMap, name: &'static str, value: Option<&str>| {
        if let Some(Ok(v)) = value.map(HeaderValue::from_str) {
            headers.insert(name, v);
        }
    };
    set(&mut parts.headers, "x-gk-tenant", tenant.as_deref());
    set(&mut parts.headers, "x-gk-principal", principal.as_deref());
    set(&mut parts.headers, "x-gk-correlation", Some(&correlation));
    let upstream_req = Request::from_parts(parts, body);
    let failed = |why: String| {
        audit::emit(audit::upstream_failure(&up.name, route.id(), tenant.clone(), &correlation, &why));
        if let Some(c) = metrics::counter("gk_upstream_failures_total", &[("upstream", &up.name)]) {
            c.inc();
        }
        AppError::new("upstream_unavailable", "proxy").detail(why).into_response()
    };
    match tokio::time::timeout(Duration::from_millis(up.timeout_ms), client().request(upstream_req)).await {
        Ok(Ok(resp)) => {
            let allowed = &snap.rows.headers.pass_response;
            let (mut p, b) = resp.into_parts();
            let drop_keys: Vec<HeaderName> = p.headers.keys().filter(|k| !allowed.iter().any(|a| a.eq_ignore_ascii_case(k.as_str()))).cloned().collect();
            for k in drop_keys {
                p.headers.remove(&k);
            }
            Response::from_parts(p, Body::new(b))
        }
        Ok(Err(e)) => failed(e.to_string()),
        Err(_) => failed(format!("no response within {} ms", up.timeout_ms)),
    }
}
