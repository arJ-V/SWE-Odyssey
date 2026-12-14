use super::{take, Req, SlotFuture};
use axum::response::{IntoResponse, Response};
use gk_auth::Principal;
use gk_core::error::AppError;
use gk_core::ext::{RouteMatch, TenantCtx};
use gk_core::snapshot;
use std::convert::Infallible;
use std::task::{Context, Poll};
use tower::{Layer, Service};

#[derive(Clone, Default)]
pub struct TenantLayer;

impl<S> Layer<S> for TenantLayer {
    type Service = TenantSlot<S>;
    fn layer(&self, inner: S) -> TenantSlot<S> {
        TenantSlot { inner }
    }
}

#[derive(Clone)]
pub struct TenantSlot<S> {
    inner: S,
}

fn pin_param(uri: &http::Uri, param: &str, tenant: &str) -> Option<http::Uri> {
    let query = uri.query().unwrap_or("");
    let mut pairs: Vec<(String, String)> = query
        .split('&')
        .filter(|p| !p.is_empty())
        .filter_map(|p| p.split_once('=').map(|(k, v)| (k.to_string(), v.to_string())))
        .filter(|(k, _)| k != param)
        .collect();
    pairs.push((param.to_string(), tenant.to_string()));
    let q: Vec<String> = pairs.into_iter().map(|(k, v)| format!("{}={}", k, v)).collect();
    format!("{}?{}", uri.path(), q.join("&")).parse().ok()
}

impl<S> Service<Req> for TenantSlot<S>
where
    S: Service<Req, Response = Response, Error = Infallible> + Clone + Send + 'static,
    S::Future: Send + 'static,
{
    type Response = Response;
    type Error = Infallible;
    type Future = SlotFuture;

    fn poll_ready(&mut self, cx: &mut Context<'_>) -> Poll<Result<(), Infallible>> {
        self.inner.poll_ready(cx)
    }

    fn call(&mut self, mut req: Req) -> SlotFuture {
        let mut inner = take(&mut self.inner);
        Box::pin(async move {
            let snap = snapshot::current();
            let tenant = req.extensions().get::<Principal>().and_then(|p| p.tenant().map(str::to_string));
            if let Some(t) = tenant {
                let Some(row) = snap.rows.tenants.get(&t) else {
                    return Ok(AppError::new("tenant_unknown", "tenant").into_response());
                };
                let ctx = TenantCtx { tenant: t.clone(), plan: row.plan.clone() };
                let is_basic = matches!(req.extensions().get::<Principal>(), Some(Principal::Basic { .. }));
                if let Some(param) = req.extensions().get::<RouteMatch>().and_then(|r| r.tenant_param.clone()) {
                    if is_basic {
                        if let Some(uri) = pin_param(req.uri(), &param, &t) {
                            *req.uri_mut() = uri;
                        }
                    }
                }
                req.extensions_mut().insert(ctx);
            }
            inner.call(req).await
        })
    }
}
