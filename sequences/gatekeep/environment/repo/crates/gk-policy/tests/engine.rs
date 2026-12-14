//! The layer engine, one layer at a time.
use gk_auth::token::Claims;
use gk_auth::Principal;
use gk_policy::compile::{CompiledBundle, CompiledRule};
use gk_policy::engine::{evaluate, Decision, Request};

fn token(tenant: &str, scopes: &[&str]) -> Principal {
    Principal::Token(Claims {
        jti: "test-1".into(),
        ten: tenant.into(),
        sub: "test".into(),
        scp: scopes.iter().map(|s| s.to_string()).collect(),
        exp: i64::MAX,
        pfx: None,
        par: None,
    })
}

fn rule(id: &str, allow: bool, scopes: &[&str], tenants: &[&str], resources: &[&str]) -> CompiledRule {
    CompiledRule {
        id: id.into(),
        allow,
        principals: vec!["token:*".into()],
        scopes: scopes.iter().map(|s| s.to_string()).collect(),
        tenants: tenants.iter().map(|s| s.to_string()).collect(),
        actions: vec!["GET".into()],
        resources: resources.iter().map(|s| s.to_string()).collect(),
    }
}

fn bundle(layer: &str, routes: &[&str], rules: Vec<CompiledRule>) -> CompiledBundle {
    CompiledBundle { layer: layer.into(), name: "test".into(), version: 1, routes: routes.iter().map(|s| s.to_string()).collect(), rules }
}

fn request<'a>(p: &'a Principal, path: &'a str, resource_tenant: &'a str) -> Request<'a> {
    Request { principal: p, method: "GET", path, route_id: "orders", resource_tenant }
}

#[test]
fn a_matching_allow_decides() {
    let layers = vec![("route", vec![bundle("route", &["orders"], vec![rule("read", true, &["orders:read"], &["*"], &["/t/*/orders/**"])])])];
    let p = token("t-acme", &["orders:read"]);
    assert!(matches!(evaluate(&layers, &request(&p, "/t/t-acme/orders/1", "t-acme")), Decision::Allow { .. }));
}

#[test]
fn a_missing_scope_reaches_no_decision() {
    let layers = vec![("route", vec![bundle("route", &["orders"], vec![rule("read", true, &["orders:read"], &["*"], &["/t/*/orders/**"])])])];
    let p = token("t-acme", &[]);
    assert_eq!(evaluate(&layers, &request(&p, "/t/t-acme/orders/1", "t-acme")), Decision::NoDecision);
}

#[test]
fn deny_beats_allow_inside_a_layer() {
    let layers = vec![(
        "tenant",
        vec![bundle(
            "tenant",
            &[],
            vec![rule("own", true, &[], &["*"], &["/t/*/**"]), rule("deny-other-tenants", false, &[], &["$other"], &["/t/*/**"])],
        )],
    )];
    let p = token("t-acme", &[]);
    assert!(matches!(evaluate(&layers, &request(&p, "/t/t-birch/orders/1", "t-birch")), Decision::Deny { .. }));
    assert!(matches!(evaluate(&layers, &request(&p, "/t/t-acme/orders/1", "t-acme")), Decision::Allow { .. }));
}

#[test]
fn route_bundles_apply_to_their_routes_only() {
    let layers = vec![("route", vec![bundle("route", &["files"], vec![rule("read", true, &[], &["*"], &["/t/*/**"])])])];
    let p = token("t-acme", &[]);
    assert_eq!(evaluate(&layers, &request(&p, "/t/t-acme/orders/1", "t-acme")), Decision::NoDecision);
}
