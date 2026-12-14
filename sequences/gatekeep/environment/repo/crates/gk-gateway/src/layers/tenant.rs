//! The tenant slot (ADR 0002): the only maker of `TenantCtx`, the credential's tenant and its
//! plan. The tenant a request reads or writes comes from its route (`RouteMatch`); whether the
//! two may differ is policy's decision, not this slot's.
use super::slot;
use axum::response::IntoResponse;
use gk_auth::Principal;
use gk_core::error::AppError;
use gk_core::ext::{RouteMatch, TenantCtx};
use gk_core::snapshot;

/// The request URI with every `param=` pair of its query replaced by one `param=<tenant>`.
fn pin_param(uri: &http::Uri, param: &str, tenant: &str) -> Option<http::Uri> {
    let mut pairs: Vec<&str> = uri
        .query()
        .unwrap_or("")
        .split('&')
        .filter(|p| !p.is_empty() && p.split('=').next() != Some(param))
        .collect();
    let pinned = format!("{}={}", param, tenant);
    pairs.push(&pinned);
    format!("{}?{}", uri.path(), pairs.join("&")).parse().ok()
}

slot!(TenantLayer, TenantSlot, |req, inner| {
    let Some(principal) = req.extensions().get::<Principal>().cloned() else {
        return inner.call(req).await;
    };
    let snap = snapshot::current();
    let tenant = principal.tenant().to_string();
    let Some(row) = snap.rows.tenants.get(&tenant) else {
        return Ok(AppError::new("tenant_unknown", "tenant").detail(tenant).into_response());
    };
    let ctx = TenantCtx { tenant: tenant.clone(), plan: row.plan.clone() };
    if let Principal::Basic { .. } = principal {
        // Report bots: the legacy services read the tenant from a query parameter.
        let param = req.extensions().get::<RouteMatch>().and_then(|r| r.route.tenant_param.clone());
        if let Some(uri) = param.and_then(|p| pin_param(req.uri(), &p, &tenant)) {
            *req.uri_mut() = uri;
        }
    }
    req.extensions_mut().insert(ctx);
    inner.call(req).await
});
