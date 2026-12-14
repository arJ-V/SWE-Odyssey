//! Bundles from source to decision (ADR 0003): written as policies/ writes them, compiled against a
//! running system the way the gateway compiles every active version (the second check), then
//! evaluated across the three layers. engine.rs holds one layer at a time; this file holds the
//! order of layers, what the compiler refuses, and how a decision names who made it (what access
//! records keep as `decided_by` and explain shows).
use gk_auth::token::Claims;
use gk_auth::Principal;
use gk_core::config::{BundleRow, ConfigRows, RouteDef};
use gk_core::snapshot::Snapshot;
use gk_policy::compile::{compile, CompiledBundle};
use gk_policy::dsl::{self, Effect};
use gk_policy::engine::{evaluate, Decision, Request};
use gk_policy::layers::{layer_name, ORDER};
use serde::Deserialize;
use serde_json::json;

const ROUTES: &str = r#"
[[route]]
id = "orders"
prefix = "/t/{tenant}/orders"
upstream = "orders-svc"
tier = "standard"
methods = ["GET"]
auth = ["token", "key"]
tenant_from = "path"

[[route]]
id = "invoices"
prefix = "/t/{tenant}/invoices"
upstream = "ledger-svc"
tier = "standard"
methods = ["GET"]
auth = ["token", "key"]
tenant_from = "path"
"#;

#[derive(Deserialize)]
struct RoutesFile {
    route: Vec<RouteDef>,
}

fn system(deployed: &[(&str, &str, i32, &str)]) -> Snapshot {
    let mut rows = ConfigRows::default();
    rows.routes = toml::from_str::<RoutesFile>(ROUTES).unwrap().route;
    rows.scopes = ["orders:read", "invoices:read", "support:read"].iter().map(|s| s.to_string()).collect();
    rows.bundles = deployed
        .iter()
        .map(|(layer, name, version, source)| BundleRow {
            layer: layer.to_string(),
            name: name.to_string(),
            version: *version,
            source: source.to_string(),
            sha256: String::new(),
            active: false,
        })
        .collect();
    Snapshot::from_rows(1, rows)
}

fn compiled(source: &str) -> CompiledBundle {
    compiled_in(&system(&[]), source)
}

fn compiled_in(snap: &Snapshot, source: &str) -> CompiledBundle {
    let b = dsl::parse(source).unwrap_or_else(|e| panic!("does not parse: {}", e));
    compile(&b, snap).unwrap_or_else(|e| panic!("does not compile: {}", e))
}

fn refusal(source: &str) -> String {
    refusal_in(&system(&[]), source)
}

fn refusal_in(snap: &Snapshot, source: &str) -> String {
    let b = dsl::parse(source).unwrap_or_else(|e| panic!("does not parse: {}", e));
    compile(&b, snap).err().unwrap_or_else(|| panic!("compiled: {}", source))
}

fn token(tenant: &str, scopes: &[&str]) -> Principal {
    Principal::Token(serde_json::from_value::<Claims>(json!({ "jti": "j-1", "ten": tenant, "sub": "s", "scp": scopes, "exp": 4_102_444_800i64 })).unwrap())
}

fn key(tenant: &str, name: &str, scopes: &[&str]) -> Principal {
    Principal::Key { tenant: tenant.into(), name: name.into(), scopes: scopes.iter().map(|s| s.to_string()).collect() }
}

/// The decision as `allow <bundle> <rule>`, `deny ...` or `none`.
fn decide(layers: &[(&'static str, Vec<CompiledBundle>)], p: &Principal, path: &str, route: &str, resource_tenant: &str) -> String {
    let req = Request { principal: p, method: "GET", path, route_id: route, resource_tenant };
    match evaluate(layers, &req) {
        Decision::Allow { bundle, rule, .. } => format!("allow {} {}", bundle, rule),
        Decision::Deny { bundle, rule, .. } => format!("deny {} {}", bundle, rule),
        Decision::NoDecision => "none".into(),
        #[allow(unreachable_patterns)]
        other => format!("{:?}", other),
    }
}

const SUPPORT: &str = r#"
layer = "platform"
name = "support"
version = 2
[[rule]]
id = "staff-read"
effect = "allow"
principals = ["token:t-platform/*"]
scopes = ["support:read"]
tenants = ["*"]
actions = ["GET"]
resources = ["/t/*/**"]
[[rule]]
id = "no-invoices-for-staff"
effect = "deny"
principals = ["token:t-platform/*"]
tenants = ["*"]
resources = ["/t/*/invoices/**"]
"#;

const ISOLATION: &str = r#"
layer = "tenant"
name = "isolation"
version = 7
[[rule]]
id = "deny-other-tenants"
effect = "deny"
principals = ["token:*", "key:*"]
tenants = ["$other"]
actions = ["*"]
resources = ["/t/*/**"]
"#;

const ORDERS: &str = r#"
layer = "route"
name = "orders"
version = 3
routes = ["orders"]
[[rule]]
id = "orders-read"
effect = "allow"
principals = ["token:*", "key:*"]
scopes = ["orders:read"]
tenants = ["*"]
actions = ["GET"]
resources = ["/t/*/orders/**"]
"#;

fn stack() -> Vec<(&'static str, Vec<CompiledBundle>)> {
    vec![("platform", vec![compiled(SUPPORT)]), ("tenant", vec![compiled(ISOLATION)]), ("route", vec![compiled(ORDERS)])]
}

#[test]
fn the_layers_are_platform_then_tenant_then_route() {
    assert_eq!(ORDER, ["platform", "tenant", "route"]);
    assert_eq!(layer_name("tenant"), Some("tenant"));
    assert_eq!(layer_name("global"), None);
}

#[test]
fn an_own_tenant_read_passes_the_upper_layers_and_is_decided_by_its_route_bundle() {
    let p = token("t-devco", &["orders:read"]);
    assert_eq!(decide(&stack(), &p, "/t/t-devco/orders/1", "orders", "t-devco"), "allow route/orders@3 route/orders:orders-read");
}

#[test]
fn a_tenant_layer_deny_ends_evaluation_before_the_route_layer_allows() {
    let p = token("t-devco", &["orders:read"]);
    assert_eq!(decide(&stack(), &p, "/t/t-devlab/orders/1", "orders", "t-devlab"), "deny tenant/isolation@7 tenant/isolation:deny-other-tenants");
}

#[test]
fn a_platform_allow_ends_evaluation_before_the_tenant_layer_denies() {
    let staff = token("t-platform", &["support:read"]);
    assert_eq!(decide(&stack(), &staff, "/t/t-devlab/orders/1", "orders", "t-devlab"), "allow platform/support@2 platform/support:staff-read");
}

#[test]
fn inside_the_platform_layer_a_deny_beats_an_allow() {
    let staff = token("t-platform", &["support:read"]);
    assert_eq!(
        decide(&stack(), &staff, "/t/t-devlab/invoices/1", "invoices", "t-devlab"),
        "deny platform/support@2 platform/support:no-invoices-for-staff"
    );
}

#[test]
fn a_request_no_rule_matches_is_no_decision() {
    let p = token("t-devco", &[]);
    assert_eq!(decide(&stack(), &p, "/t/t-devco/orders/1", "orders", "t-devco"), "none", "orders-read needs its scope");
    let p = token("t-devco", &["invoices:read"]);
    assert_eq!(decide(&stack(), &p, "/t/t-devco/invoices/1", "invoices", "t-devco"), "none", "no route bundle lists invoices");
}

#[test]
fn a_route_bundle_never_decides_for_a_route_it_does_not_list() {
    let p = key("t-devco", "sync", &["orders:read"]);
    // The path is under orders, but the request was routed to invoices: the bundle is skipped.
    assert_eq!(decide(&stack(), &p, "/t/t-devco/orders/1", "invoices", "t-devco"), "none");
}

#[test]
fn every_scope_a_rule_names_is_required() {
    let src = r#"
layer = "route"
name = "both"
version = 1
routes = ["orders"]
[[rule]]
id = "both"
effect = "allow"
principals = ["key:*"]
scopes = ["orders:read", "invoices:read"]
resources = ["/t/*/orders/**"]
"#;
    let layers = vec![("route", vec![compiled(src)])];
    assert_eq!(decide(&layers, &key("t-a", "k", &["orders:read"]), "/t/t-a/orders", "orders", "t-a"), "none");
    assert_eq!(decide(&layers, &key("t-a", "k", &["orders:read", "invoices:read"]), "/t/t-a/orders", "orders", "t-a"), "allow route/both@1 route/both:both");
}

#[test]
fn empty_tenants_and_actions_match_any_but_empty_principals_or_resources_match_nothing() {
    let src = r#"
layer = "route"
name = "open"
version = 1
routes = ["orders"]
[[rule]]
id = "any-tenant-any-method"
effect = "allow"
principals = ["key:*"]
resources = ["/t/*/orders/**"]
[[rule]]
id = "nobody"
effect = "deny"
resources = ["/t/*/orders/**"]
"#;
    let layers = vec![("route", vec![compiled(src)])];
    let req = |m: &'static str| {
        let p = key("t-a", "k", &[]);
        let r = Request { principal: &p, method: m, path: "/t/t-b/orders/1", route_id: "orders", resource_tenant: "t-b" };
        evaluate(&layers, &r)
    };
    for m in ["GET", "DELETE"] {
        assert!(matches!(req(m), Decision::Allow { .. }), "{}: a deny without principals matched", m);
    }
}

#[test]
fn a_decision_names_its_layer() {
    let p = token("t-devco", &["orders:read"]);
    let req = Request { principal: &p, method: "GET", path: "/t/t-devlab/orders/1", route_id: "orders", resource_tenant: "t-devlab" };
    match evaluate(&stack(), &req) {
        Decision::Deny { layer, .. } => assert_eq!(layer, "tenant"),
        other => panic!("{:?}", other),
    }
}

#[test]
fn compiling_keeps_every_rule_with_its_conditions() {
    let c = compiled(ORDERS);
    assert_eq!((c.layer.as_str(), c.name.as_str(), c.version), ("route", "orders", 3));
    assert_eq!(c.routes, ["orders"]);
    assert_eq!(c.rules.len(), 1);
    let r = &c.rules[0];
    assert!(r.allow);
    assert_eq!(r.principals, ["token:*", "key:*"]);
    assert_eq!(r.scopes, ["orders:read"]);
    assert_eq!(r.actions, ["GET"]);
}

#[test]
fn the_compiler_refuses_a_kind_no_credential_produces() {
    let e = refusal(&ORDERS.replace("\"token:*\", \"key:*\"", "\"cert:*\""));
    assert!(e.contains("principal kind \"cert\" is not produced by any credential"), "{}", e);
    assert!(e.contains("bundle route/orders v3: rule orders-read"), "{}", e);
}

#[test]
fn the_compiler_refuses_a_scope_outside_the_catalog() {
    let e = refusal(&ORDERS.replace("scopes = [\"orders:read\"]", "scopes = [\"orders:everything\"]"));
    assert!(e.contains("scope \"orders:everything\" is not in the scope catalog"), "{}", e);
}

#[test]
fn the_compiler_refuses_a_route_that_does_not_exist() {
    let e = refusal(&ORDERS.replace("routes = [\"orders\"]", "routes = [\"orders\", \"refunds\"]"));
    assert!(e.contains("route \"refunds\" does not exist"), "{}", e);
}

#[test]
fn the_compiler_refuses_a_resource_no_route_of_the_bundle_serves() {
    let e = refusal(&ORDERS.replace("resources = [\"/t/*/orders/**\"]", "resources = [\"/t/*/invoices/**\"]"));
    assert!(e.contains("resource \"/t/*/invoices/**\" matches no route"), "{}", e);
    // Outside the route layer a resource may reach any route.
    let ok = compiled(&ISOLATION.replace("/t/*/**", "/t/*/invoices/**"));
    assert_eq!(ok.rules.len(), 1);
}

#[test]
fn a_new_version_must_keep_or_retire_every_rule_of_the_one_it_supersedes() {
    let v3 = ORDERS;
    let v4_dropping = r#"
layer = "route"
name = "orders"
version = 4
supersedes = 3
routes = ["orders"]
"#;
    let deployed = system(&[("route", "orders", 3, v3)]);
    let e = refusal_in(&deployed, v4_dropping);
    assert!(e.contains("drops rule orders-read of v3 without listing it in retires"), "{}", e);
    let v4_retiring = v4_dropping.replace("supersedes = 3", "supersedes = 3\nretires = [\"orders-read\"]");
    assert!(compiled_in(&deployed, &v4_retiring).rules.is_empty());
    let v4_keeping = format!("{}{}", v4_dropping, &v3[v3.find("[[rule]]").unwrap()..]);
    assert_eq!(compiled_in(&deployed, &v4_keeping).rules.len(), 1);
}

#[test]
fn a_version_cannot_supersede_one_that_was_never_deployed() {
    let v4 = ORDERS.replace("version = 3", "version = 4\nsupersedes = 3");
    let e = refusal(&v4);
    assert!(e.contains("supersedes v3, which was never deployed"), "{}", e);
}

#[test]
fn the_bundle_format_refuses_unknown_fields() {
    assert!(dsl::parse(&ORDERS.replace("effect = \"allow\"", "effect = \"allow\"\npriority = 1")).is_err());
    assert!(dsl::parse(&ORDERS.replace("version = 3", "version = 3\nowner = \"x\"")).is_err());
    assert!(dsl::parse(&ORDERS.replace("effect = \"allow\"", "effect = \"permit\"")).is_err());
    let b = dsl::parse(ORDERS).unwrap();
    assert_eq!(b.rule[0].effect, Effect::Allow);
    assert!(b.retires.is_empty() && b.supersedes.is_none());
}

#[test]
fn a_parse_error_is_one_line() {
    let e = dsl::parse("layer = \"route\"\nname = 3\n").err().unwrap();
    assert!(!e.contains('\n'), "{:?}", e);
}
