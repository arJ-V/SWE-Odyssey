//! The only place layers are applied, after every route and the proxy fallback (H1, ADR 0001).
use crate::layers::{auth::AuthLayer, limits::LimitsLayer, normalize::NormalizeLayer, policy::PolicyLayer, tenant::TenantLayer, trace::TraceLayer};
use axum::Router;
use tower::limit::ConcurrencyLimitLayer;
use tower::timeout::TimeoutLayer;
use tower::ServiceBuilder;

pub fn build() -> Router {
    let routes = crate::router::local_routes();
    routes.layer(
        ServiceBuilder::new()
            .layer(TraceLayer)
            .layer(NormalizeLayer)
            .layer(AuthLayer)
            .layer(TenantLayer)
            .layer(LimitsLayer)
            .layer(PolicyLayer),
    )
}

/// The admin listener's own stack (no tenant slots).
pub fn admin() -> Router {
    crate::admin::routes().layer(
        ServiceBuilder::new()
            .layer(axum::error_handling::HandleErrorLayer::new(|_: tower::BoxError| async { http::StatusCode::SERVICE_UNAVAILABLE }))
            .layer(TimeoutLayer::new(std::time::Duration::from_secs(10)))
            .layer(ConcurrencyLimitLayer::new(64)),
    )
}
