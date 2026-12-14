use super::{take, Req, SlotFuture};
use axum::response::{IntoResponse, Response};
use gk_core::error::AppError;
use gk_core::ext::{NormalizedPath, RouteMatch};
use gk_core::snapshot::{self, capture};
use std::convert::Infallible;
use std::sync::Arc;
use std::task::{Context, Poll};
use tower::{Layer, Service};

#[derive(Clone, Default)]
pub struct NormalizeLayer;

impl<S> Layer<S> for NormalizeLayer {
    type Service = Normalize<S>;
    fn layer(&self, inner: S) -> Normalize<S> {
        Normalize { inner }
    }
}

#[derive(Clone)]
pub struct Normalize<S> {
    inner: S,
}

impl<S> Service<Req> for Normalize<S>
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
            let raw = req.uri().path().to_string();
            let path = gk_core::path::normalize_v1(&raw);
            let snap = snapshot::current();
            if let Some(route) = snap.route_for(&path) {
                let resource_tenant = capture(&route.prefix, &path, "tenant");
                req.extensions_mut().insert(RouteMatch {
                    route_id: Arc::from(route.id.as_str()),
                    upstream: Arc::from(route.upstream.as_str()),
                    tier: route.tier,
                    auth: route.auth.clone(),
                    resource_tenant,
                    tenant_param: route.tenant_param.clone(),
                    scope: route.scope.clone(),
                    encoded_slash_pass: route.encoded_slash.as_deref() == Some("pass"),
                });
            } else if !path.starts_with("/healthz") && !path.starts_with("/v1/tokens") {
                return Ok(AppError::new("route_not_found", "normalize").into_response());
            }
            req.extensions_mut().insert(NormalizedPath(path));
            inner.call(req).await
        })
    }
}
