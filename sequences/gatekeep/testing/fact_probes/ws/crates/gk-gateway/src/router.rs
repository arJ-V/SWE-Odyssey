use axum::routing::{get, post};
use axum::Router;

/// The only place local routes are added (H1-stack).
pub fn local_routes() -> Router {
    Router::new()
        .route("/healthz", get(crate::local::healthz))
        .route("/v1/tokens/child", post(crate::local::mint_child))
        .fallback(crate::proxy::forward)
}
