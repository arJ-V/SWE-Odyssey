//! The limits slot (ADR 0005): runs the limiter instances listed for the route's tier, in the
//! snapshot's order, each with the key its key kind gives (gk-limits key.rs). A refusal is
//! audited through `audit::limit_event` and answered with the limiter's error.
use super::slot;
use axum::response::IntoResponse;
use gk_auth::Principal;
use gk_core::ext::{LimitGrants, RouteMatch, TraceCtx};
use gk_core::{audit, metrics, snapshot};
use gk_limits::key;
use gk_limits::registry::Limiters;
use gk_limits::Admission;

slot!(LimitsLayer, LimitsSlot, |req, inner| {
    let Some(route) = req.extensions().get::<RouteMatch>().cloned() else {
        return inner.call(req).await;
    };
    let snap = snapshot::current();
    let Some(limiters) = snap.part::<Limiters>("limits") else {
        return inner.call(req).await;
    };
    let correlation = req.extensions().get::<TraceCtx>().map(|t| t.correlation_id.clone()).unwrap_or_default();
    let tenant = req.extensions().get::<Principal>().map(|p| p.tenant().to_string());
    let tier = route.tier();
    let mut names = Vec::new();
    for instance in &limiters.instances {
        let lim = &instance.limiter;
        if !lim.tiers().contains(&tier) {
            continue;
        }
        let Some(k) = key::extract(lim.key_kind(), req.extensions()) else { continue };
        match lim.admit(&k, tier) {
            Admission::Admit(grant) => {
                names.push(lim.name().to_string());
                grant.commit();
            }
            Admission::Refuse(refusal) => {
                audit::emit(audit::limit_event(
                    lim.name(),
                    &k,
                    route.id(),
                    tier.as_str(),
                    "refuse",
                    refusal.retry_after_s,
                    tenant.clone(),
                    &correlation,
                    refusal.detail,
                    refusal.internal,
                ));
                if let Some(c) = metrics::counter("gk_limit_refusals_total", &[("limiter", lim.name())]) {
                    c.inc();
                }
                return Ok(refusal.error.into_response());
            }
        }
    }
    req.extensions_mut().insert(LimitGrants { names });
    inner.call(req).await
});
