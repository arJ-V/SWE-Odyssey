//! The policy slot (ADR 0003): a write route's `scope` first, then the compiled layers. Local
//! routes and routes that take no credential are not governed by policy. The deciding bundle goes
//! on the request's access record (ADR 0010).
use super::slot;
use gk_core::access::AccessEntry;
use axum::response::IntoResponse;
use gk_auth::Principal;
use gk_core::error::AppError;
use gk_core::ext::{NormalizedPath, RouteMatch};
use gk_core::{metrics, snapshot};
use gk_policy::engine::{evaluate, Decision, Request as PolicyRequest};
use gk_policy::reload::CompiledPolicy;

slot!(PolicyLayer, PolicySlot, |req, inner| {
    let Some(route) = req.extensions().get::<RouteMatch>().cloned() else {
        return inner.call(req).await;
    };
    if route.local || route.route.auth.is_empty() {
        return inner.call(req).await;
    }
    let Some(principal) = req.extensions().get::<Principal>().cloned() else {
        return Ok(AppError::new("token_required", "policy").into_response());
    };
    if let Some(scope) = &route.route.scope {
        if !principal.has_scope(scope) {
            return Ok(AppError::new("scope_missing", "policy").detail(format!("route {} needs {}", route.id(), scope)).into_response());
        }
    }
    let snap = snapshot::current();
    let compiled = snap.part::<CompiledPolicy>("policy").unwrap_or_default();
    let path = req.extensions().get::<NormalizedPath>().map(|p| p.0.clone()).unwrap_or_default();
    let resource_tenant = route.resource_tenant.clone().unwrap_or_else(|| principal.tenant().to_string());
    let method = req.method().as_str().to_string();
    let decision = evaluate(
        &compiled.layers,
        &PolicyRequest { principal: &principal, method: &method, path: &path, route_id: route.id(), resource_tenant: &resource_tenant },
    );
    let decided_by = match &decision {
        Decision::Allow { bundle, .. } | Decision::Deny { bundle, .. } => Some(bundle.clone()),
        Decision::NoDecision => None,
    };
    if let Some(entry) = req.extensions().get::<AccessEntry>() {
        entry.update(|r| r.decided_by = decided_by);
    }
    let (layer, why) = match decision {
        Decision::Allow { .. } => return inner.call(req).await,
        Decision::Deny { layer, rule, .. } => (layer, format!("denied by {}", rule)),
        Decision::NoDecision => ("none", "no layer decided".to_string()),
    };
    if let Some(c) = metrics::counter("gk_policy_denials_total", &[("layer", layer)]) {
        c.inc();
    }
    Ok(AppError::new("policy_denied", "policy").detail(why).into_response())
});
