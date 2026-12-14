//! The auth slot: the request's credential, checked against what its route accepts (`auth` in
//! gateway/routes.toml), becomes a `Principal` through the authenticator that takes it
//! (gk_auth::AUTHENTICATORS). Routes with no `auth` take no credential.
use super::{slot, Req};
use axum::response::IntoResponse;
use gk_auth::{authn, Principal, Scheme};
use gk_core::access::AccessEntry;
use gk_core::error::AppError;
use gk_core::ext::{AuthKind, NormalizedPath, RouteMatch};
use gk_core::{metrics, snapshot};

fn presented(req: &Req) -> Option<(Scheme, &str)> {
    let header = req.headers().get(http::header::AUTHORIZATION)?.to_str().ok()?;
    if let Some(t) = header.strip_prefix("Bearer ") {
        return Some((Scheme::Bearer, t.trim()));
    }
    header.strip_prefix("Basic ").map(|b| (Scheme::Basic, b))
}

fn authenticate(req: &Req, route: &RouteMatch) -> Result<Principal, AppError> {
    let snap = snapshot::current();
    let Some((scheme, value)) = presented(req) else {
        return Err(AppError::new("token_required", "auth"));
    };
    let Some(authenticator) = authn::find(scheme, value) else {
        return Err(AppError::new("credential_not_accepted", "auth"));
    };
    let kind = AuthKind::of_kind(authenticator.kind);
    let accepted = kind.map(|k| route.route.auth.contains(&k)).unwrap_or(false)
        // basic_fallback (gateway/routes.toml): every route that takes a credential also takes a
        // Basic login.
        || (kind == Some(AuthKind::Basic) && snap.rows.route_settings.basic_fallback);
    if !accepted {
        return Err(AppError::new("credential_not_accepted", "auth"));
    }
    let result = (authenticator.authenticate)(&snap, value);
    if kind == Some(AuthKind::Basic) {
        if let Some(c) = metrics::counter("gk_basic_auth_total", &[("result", if result.is_ok() { "ok" } else { "failed" })]) {
            c.inc();
        }
    }
    let principal = result?;
    if let Principal::Token(claims) = &principal {
        if let Some(prefix) = &claims.pfx {
            let path = req.extensions().get::<NormalizedPath>().map(|p| p.0.as_str()).unwrap_or("");
            if !path.starts_with(prefix.as_str()) {
                return Err(AppError::new("path_not_allowed", "auth").detail(format!("token limited to {}", prefix)));
            }
        }
    }
    Ok(principal)
}

slot!(AuthLayer, Auth, |req, inner| {
    let Some(route) = req.extensions().get::<RouteMatch>().cloned() else {
        return Ok(AppError::new("route_not_found", "auth").into_response());
    };
    if route.route.auth.is_empty() {
        return inner.call(req).await;
    }
    match authenticate(&req, &route) {
        Ok(p) => {
            if let Some(entry) = req.extensions().get::<AccessEntry>() {
                let (actor, actor_tenant) = (p.id(), p.tenant().to_string());
                entry.update(|r| {
                    r.actor = Some(actor);
                    if r.tenant.is_none() {
                        r.tenant = Some(actor_tenant.clone());
                    }
                    r.actor_tenant = Some(actor_tenant);
                });
            }
            req.extensions_mut().insert(p);
            inner.call(req).await
        }
        Err(e) => Ok(e.into_response()),
    }
});
