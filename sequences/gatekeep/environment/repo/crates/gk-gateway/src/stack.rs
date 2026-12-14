//! The slot stack (ADR 0001, gateway/stack.toml). This is the only place layers are applied, and
//! they are applied after every route and the proxy fallback have been added (router.rs), so every
//! request, local or proxied, passes every slot in order.
use crate::layers::{auth::AuthLayer, limits::LimitsLayer, normalize::NormalizeLayer, policy::PolicyLayer, tenant::TenantLayer, trace::TraceLayer};
use axum::Router;
use tower::ServiceBuilder;

/// The proxy listener: trace, normalize, auth, tenant, limits, policy, then the local routes or the
/// proxy.
pub fn build() -> Router {
    crate::router::local_routes().layer(
        ServiceBuilder::new()
            .layer(TraceLayer)
            .layer(NormalizeLayer)
            .layer(AuthLayer)
            .layer(TenantLayer)
            .layer(LimitsLayer)
            .layer(PolicyLayer),
    )
}

/// The admin listener: its routes behind the trace slot only (correlation ids, error rendering).
pub fn admin() -> Router {
    crate::router::admin_routes().layer(TraceLayer)
}
