//! The normalize slot: the request path every later slot sees (`NormalizedPath`, through
//! `path::normalize_v1`), and the route it matches (`RouteMatch`): one of the gateway's own routes
//! (router.rs) or a proxied route of the snapshot.
use super::slot;
use axum::response::IntoResponse;
use gk_core::access::AccessEntry;
use gk_core::error::AppError;
use gk_core::ext::{NormalizedPath, RouteMatch};
use gk_core::snapshot::{self, RouteLookup};
use std::sync::Arc;

slot!(NormalizeLayer, Normalize, |req, inner| {
    let entry = req.extensions().get::<AccessEntry>().cloned().unwrap_or_default();
    let path = gk_core::path::normalize_v1(req.uri().path());
    let method = req.method().as_str().to_string();
    let route = if let Some(def) = crate::router::local_def(&path, &method) {
        RouteMatch { route: Arc::new(def), resource_tenant: None, local: true }
    } else {
        entry.update(|r| {
            r.recorded = true;
            r.path = Some(path.clone());
        });
        match snapshot::current().lookup(&path, &method) {
            RouteLookup::Found { route, resource_tenant } => RouteMatch { route, resource_tenant, local: false },
            RouteLookup::MethodNotAllowed => return Ok(AppError::new("method_not_allowed", "normalize").into_response()),
            RouteLookup::NotFound => return Ok(AppError::new("route_not_found", "normalize").into_response()),
        }
    };
    if !route.local {
        entry.update(|r| {
            r.route = Some(route.id().to_string());
            r.tier = Some(route.tier().as_str().to_string());
            r.tenant = route.resource_tenant.clone();
        });
    }
    req.extensions_mut().insert(NormalizedPath(path));
    req.extensions_mut().insert(route);
    inner.call(req).await
});
