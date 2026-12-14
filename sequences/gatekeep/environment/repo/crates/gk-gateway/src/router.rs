//! Routes. Proxied routes come from the snapshot (gateway/routes.toml); the gateway's own routes
//! are added here and only here (`local_routes`), as are the admin listener's.
use axum::routing::{get, post};
use axum::Router;
use gk_core::config::RouteDef;
use gk_core::ext::{AuthKind, Tier};

/// The gateway's own routes, as the slots see them (the normalize slot matches these first).
pub struct LocalRoute {
    pub id: &'static str,
    pub path: &'static str,
    pub method: &'static str,
    pub tier: Tier,
    pub auth: &'static [AuthKind],
}

pub const LOCAL: &[LocalRoute] = &[
    LocalRoute { id: "local-healthz", path: "/healthz", method: "GET", tier: Tier::Public, auth: &[] },
    LocalRoute { id: "local-tokens-child", path: "/v1/tokens/child", method: "POST", tier: Tier::Standard, auth: &[AuthKind::Token] },
    LocalRoute { id: "local-oauth-token", path: "/oauth/token", method: "POST", tier: Tier::Admin, auth: &[AuthKind::Key] },
];

pub fn local_def(path: &str, method: &str) -> Option<RouteDef> {
    LOCAL.iter().find(|l| l.path == path && l.method.eq_ignore_ascii_case(method)).map(|l| RouteDef {
        id: l.id.to_string(),
        prefix: l.path.to_string(),
        upstream: String::new(),
        tier: l.tier,
        methods: vec![l.method.to_string()],
        auth: l.auth.to_vec(),
        tenant_from: None,
        tenant_param: None,
        scope: None,
        encoded_slash: None,
    })
}

pub fn local_routes() -> Router {
    Router::new()
        .route("/healthz", get(crate::local::healthz))
        .route("/v1/tokens/child", post(crate::local::mint_child))
        .route("/oauth/token", post(crate::oauth::token))
        .fallback(crate::proxy::forward)
}

pub fn admin_routes() -> Router {
    Router::new()
        .route("/admin/reload", post(crate::admin::reload))
        .route("/admin/snapshot", get(crate::admin::snapshot))
        .route("/admin/clock", get(crate::admin::show_clock).post(crate::admin::advance_clock))
        .route("/admin/metrics", get(crate::admin::metrics))
        .route("/admin/explain", get(crate::explain::handler))
        .fallback(crate::admin::not_found)
}

/// The gateway's own routes and the admin listener's (ADR 0001): what the normalize slot is told
/// about each local route, and what both listeners answer where no route matches.
#[cfg(test)]
mod tests {
    use super::{admin_routes, local_def, local_routes, LOCAL};
    use axum::body::Body;
    use gk_core::config::ConfigRows;
    use gk_core::snapshot::{self, Snapshot};
    use http::Request;
    use http_body_util::BodyExt;
    use serde_json::Value;
    use std::collections::BTreeSet;
    use tower::ServiceExt;

    fn repo_file(rel: &str) -> String {
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../..").join(rel);
        std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("{}: {}", path.display(), e))
    }

    fn taxonomy_installed() {
        if snapshot::current().rows.taxonomy.codes.is_empty() {
            let mut rows = ConfigRows::default();
            rows.taxonomy = toml::from_str(&repo_file("errors/taxonomy.toml")).unwrap_or_else(|e| panic!("taxonomy: {}", e));
            snapshot::install(Snapshot::from_rows(1, rows));
        }
    }

    #[derive(serde::Deserialize)]
    struct RoutesFile {
        #[serde(default)]
        route: Vec<gk_core::config::RouteDef>,
    }

    #[test]
    fn every_local_route_is_described_to_the_slots_exactly() {
        for l in LOCAL {
            let def = local_def(l.path, l.method).unwrap_or_else(|| panic!("{} {}", l.method, l.path));
            assert_eq!((def.id.as_str(), def.prefix.as_str()), (l.id, l.path));
            assert_eq!(def.methods, [l.method.to_string()]);
            assert_eq!(def.tier, l.tier);
            assert_eq!(def.auth, l.auth);
            assert!(def.upstream.is_empty(), "{}: a local route is never proxied", l.id);
            assert!(def.tenant_from.is_none() && def.scope.is_none() && def.encoded_slash.is_none(), "{}", l.id);
            assert!(local_def(l.path, &l.method.to_ascii_lowercase()).is_some(), "{}: methods compare without case", l.id);
        }
    }

    #[test]
    fn a_local_route_is_its_exact_path_and_method() {
        for l in LOCAL {
            let other = if l.method == "GET" { "POST" } else { "GET" };
            assert!(local_def(l.path, other).is_none(), "{} {}", other, l.path);
            assert!(local_def(&format!("{}/x", l.path), l.method).is_none(), "{}: nothing below it", l.path);
            assert!(local_def(&format!("{}/", l.path), l.method).is_none(), "{}: not with a trailing slash", l.path);
        }
    }

    #[test]
    fn local_ids_are_unique_and_never_a_proxied_routes() {
        let mut ids = BTreeSet::new();
        for l in LOCAL {
            assert!(ids.insert(l.id), "{} twice", l.id);
            assert!(l.id.starts_with("local-"), "{}", l.id);
        }
        let file: RoutesFile = toml::from_str(&repo_file("gateway/routes.toml")).unwrap_or_else(|e| panic!("routes.toml: {}", e));
        let mut rows = ConfigRows::default();
        rows.routes = file.route;
        let proxied = Snapshot::from_rows(1, rows);
        for r in &proxied.routes {
            assert!(!ids.contains(r.id.as_str()), "{}: a proxied route with a local route's id", r.id);
        }
        for l in LOCAL {
            // The normalize slot matches local routes first: a proxied prefix over a local path
            // would never be reached there, and the access records would miss it.
            assert!(
                matches!(proxied.lookup(l.path, l.method), gk_core::snapshot::RouteLookup::NotFound),
                "{} {}: gateway/routes.toml also routes this path",
                l.method,
                l.path
            );
        }
    }

    #[test]
    fn the_public_local_route_takes_no_credential() {
        for l in LOCAL.iter().filter(|l| l.tier == gk_core::ext::Tier::Public) {
            assert!(l.auth.is_empty(), "{}", l.id);
        }
        for l in LOCAL.iter().filter(|l| l.tier != gk_core::ext::Tier::Public) {
            assert!(!l.auth.is_empty(), "{}: a credential-free route must be public", l.id);
        }
    }

    #[tokio::test]
    async fn healthz_answers_ok() {
        let resp = local_routes().oneshot(Request::get("/healthz").body(Body::empty()).unwrap()).await.unwrap();
        assert_eq!(resp.status().as_u16(), 200);
        let body = resp.into_body().collect().await.map(|c| c.to_bytes().to_vec()).unwrap_or_default();
        assert_eq!(body, b"ok");
    }

    async fn admin(method: &str, uri: &str) -> (u16, Value, Option<String>) {
        taxonomy_installed();
        let resp = crate::stack::admin().oneshot(Request::builder().method(method).uri(uri).body(Body::empty()).unwrap()).await.unwrap();
        let status = resp.status().as_u16();
        let correlation = resp.headers().get("x-gk-correlation").and_then(|v| v.to_str().ok()).map(str::to_string);
        let body = resp.into_body().collect().await.map(|c| c.to_bytes().to_vec()).unwrap_or_default();
        (status, serde_json::from_slice(&body).unwrap_or(Value::Null), correlation)
    }

    #[tokio::test]
    async fn the_admin_listener_renders_an_unknown_path_as_the_house_error() {
        let (status, body, correlation) = admin("GET", "/admin/nothing-here").await;
        assert_eq!(status, 404);
        assert_eq!(body["error"]["code"], "route_not_found");
        assert_eq!(body["error"]["correlation_id"].as_str(), correlation.as_deref());
        let (status, body, _) = admin("GET", "/t/t-devco/orders/1").await;
        assert_eq!((status, body["error"]["code"].as_str()), (404, Some("route_not_found")), "the admin listener proxies nothing");
    }

    #[tokio::test]
    async fn the_admin_listener_refuses_a_request_without_its_token() {
        for (m, uri) in [("GET", "/admin/snapshot"), ("GET", "/admin/clock"), ("GET", "/admin/metrics"), ("POST", "/admin/reload")] {
            let (status, body, _) = admin(m, uri).await;
            assert_eq!(status, 401, "{} {}", m, uri);
            assert_eq!(body["error"]["code"], "admin_unauthorized", "{} {}", m, uri);
        }
    }

    #[test]
    fn the_admin_routes_are_built_without_the_proxy_slots() {
        // Building the router is enough to prove the routes do not collide (axum refuses a
        // duplicate route when it is built).
        let _ = admin_routes();
        let _ = local_routes();
    }
}
