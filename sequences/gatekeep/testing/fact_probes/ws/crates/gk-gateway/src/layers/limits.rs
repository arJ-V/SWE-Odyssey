use super::{take, Req, SlotFuture};
use axum::response::{IntoResponse, Response};
use gk_auth::Principal;
use gk_core::audit;
use gk_core::error::{AppError, ErrorReport};
use gk_core::ext::{ClientAddr, LimitGrants, RouteMatch, TenantCtx, TraceCtx};
use gk_core::snapshot;
use gk_limits::key::{key_for, KeyInputs};
use gk_limits::registry::Limiters;
use gk_limits::{Admission, Grant};
use std::convert::Infallible;
use std::task::{Context, Poll};
use tower::{Layer, Service};

#[derive(Clone, Default)]
pub struct LimitsLayer;

impl<S> Layer<S> for LimitsLayer {
    type Service = LimitsSlot<S>;
    fn layer(&self, inner: S) -> LimitsSlot<S> {
        LimitsSlot { inner }
    }
}

#[derive(Clone)]
pub struct LimitsSlot<S> {
    inner: S,
}

impl<S> Service<Req> for LimitsSlot<S>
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
            let Some(route) = req.extensions().get::<RouteMatch>().cloned() else {
                return inner.call(req).await;
            };
            let limiters = snap.part::<Limiters>("limits").unwrap_or_default();
            let correlation = req.extensions().get::<TraceCtx>().map(|t| t.correlation_id.clone()).unwrap_or_default();
            let tenant = req.extensions().get::<TenantCtx>().cloned();
            let mut grants: Vec<Grant> = Vec::new();
            let mut names = Vec::new();
            for (lim, _holds) in limiters.instances.iter() {
                if !lim.tiers().contains(&route.tier) {
                    continue;
                }
                let inputs = KeyInputs {
                    client: req.extensions().get::<ClientAddr>(),
                    principal: req.extensions().get::<Principal>(),
                    tenant: tenant.as_ref(),
                };
                let Some(key) = key_for(lim.key_kind(), &inputs) else { continue };
                let admission = if let (Some(c), Some(t)) = (lim.as_any().downcast_ref::<gk_limits::concurrency::TenantInflight>(), tenant.as_ref()) {
                    c.admit_plan(&key, &t.plan)
                } else {
                    lim.admit(&key, route.tier)
                };
                match admission {
                    Admission::Admit(g) => {
                        names.push(lim.name().to_string());
                        grants.push(g);
                    }
                    Admission::Refuse { retry_after_s, detail } => {
                        let ev = audit::limit_event(
                            lim.name(),
                            &key,
                            &route.route_id,
                            route.tier.as_str(),
                            "refuse",
                            Some(retry_after_s),
                            tenant.as_ref().map(|t| t.tenant.clone()),
                            &correlation,
                            detail.clone(),
                            format!("key {}", key),
                        );
                        audit::emit(ev);
                        return Ok(AppError::new("rate_limited", "limits").detail(detail).retry_after(retry_after_s).into_response());
                    }
                }
            }
            req.extensions_mut().insert(LimitGrants { names });
            let mut resp = inner.call(req).await?;
            let refused = resp.extensions().get::<ErrorReport>().map(|r| r.0.slot == "policy" || r.0.slot == "limits").unwrap_or(false);
            if !refused {
                let mut holds = Vec::new();
                for g in grants {
                    if let Some(h) = g.commit() {
                        holds.push(h);
                    }
                }
                if !holds.is_empty() {
                    let hooks = resp.extensions_mut().get_or_insert_with(crate::proxy::CompletionHooks::default);
                    hooks.0.push(Box::new(move |_c| drop(holds)));
                }
            }
            Ok(resp)
        })
    }
}
