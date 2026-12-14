use super::{take, Req, SlotFuture};
use axum::response::{IntoResponse, Response};
use gk_auth::Principal;
use gk_core::error::AppError;
use gk_core::ext::{NormalizedPath, RouteMatch, TenantCtx};
use gk_core::snapshot;
use gk_policy::engine::{evaluate, Decision, Request as PolicyRequest};
use gk_policy::reload::CompiledPolicy;
use std::convert::Infallible;
use std::task::{Context, Poll};
use tower::{Layer, Service};

#[derive(Clone, Default)]
pub struct PolicyLayer;

impl<S> Layer<S> for PolicyLayer {
    type Service = PolicySlot<S>;
    fn layer(&self, inner: S) -> PolicySlot<S> {
        PolicySlot { inner }
    }
}

#[derive(Clone)]
pub struct PolicySlot<S> {
    inner: S,
}

impl<S> Service<Req> for PolicySlot<S>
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

    fn call(&mut self, req: Req) -> SlotFuture {
        let mut inner = take(&mut self.inner);
        Box::pin(async move {
            let Some(route) = req.extensions().get::<RouteMatch>().cloned() else {
                return inner.call(req).await;
            };
            let snap = snapshot::current();
            let compiled = snap.part::<CompiledPolicy>("policy").unwrap_or_default();
            let principal = req.extensions().get::<Principal>().cloned().unwrap_or(Principal::Anonymous);
            if matches!(principal, Principal::Anonymous) && route.auth.is_empty() {
                return inner.call(req).await;
            }
            let path = req.extensions().get::<NormalizedPath>().map(|p| p.0.clone()).unwrap_or_default();
            let own = req.extensions().get::<TenantCtx>().map(|t| t.tenant.clone()).unwrap_or_default();
            let resource_tenant = route.resource_tenant.clone().unwrap_or(own);
            let method = req.method().as_str().to_string();
            let decision = evaluate(&compiled.layers, &PolicyRequest { principal: &principal, method: &method, path: &path, resource_tenant: &resource_tenant });
            match decision {
                Decision::Allow { .. } => inner.call(req).await,
                Decision::Deny { layer, rule } => Ok(AppError::new("forbidden", "policy").detail(format!("{} {}", layer, rule)).into_response()),
                Decision::NoDecision => Ok(AppError::new("forbidden", "policy").detail("no decision").into_response()),
            }
        })
    }
}
