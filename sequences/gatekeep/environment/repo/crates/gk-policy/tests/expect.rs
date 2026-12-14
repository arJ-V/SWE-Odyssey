//! The policy tests' runner (src/expect/), on small trees written to a scratch directory: which
//! version it evaluates, the slots it runs a case through, and what it reports.
use gk_policy::expect::{run, Inputs, Report};
use std::path::{Path, PathBuf};

const ROUTES: &str = r#"
[[route]]
id = "status"
prefix = "/status"
upstream = "admin-svc"
tier = "public"
methods = ["GET"]
auth = []

[[route]]
id = "orders"
prefix = "/t/{tenant}/orders"
upstream = "orders-svc"
tier = "standard"
methods = ["GET"]
auth = ["token", "key"]
tenant_from = "path"

[[route]]
id = "orders-write"
prefix = "/t/{tenant}/orders"
upstream = "orders-svc"
tier = "standard"
methods = ["POST", "PATCH"]
auth = ["token", "key"]
tenant_from = "path"
scope = "orders:write"

[[route]]
id = "orders-bulk"
prefix = "/t/{tenant}/orders/bulk"
upstream = "orders-svc"
tier = "bulk"
methods = ["GET"]
auth = ["token"]
tenant_from = "path"
"#;

const ISOLATION: &str = r#"
layer = "tenant"
name = "isolation"
version = 1

[[rule]]
id = "deny-other-tenants"
effect = "deny"
principals = ["token:*", "key:*"]
tenants = ["$other"]
actions = ["*"]
resources = ["/t/*/**"]
"#;

const ORDERS_V1: &str = r#"
layer = "route"
name = "orders"
version = 1
routes = ["orders", "orders-write", "orders-bulk"]

[[rule]]
id = "orders-read"
effect = "allow"
principals = ["token:*", "key:*"]
scopes = ["orders:read"]
tenants = ["*"]
actions = ["GET"]
resources = ["/t/*/orders/**"]
"#;

const ORDERS_V2: &str = r#"
layer = "route"
name = "orders"
version = 2
supersedes = 1
routes = ["orders", "orders-write", "orders-bulk"]

[[rule]]
id = "orders-read"
effect = "allow"
principals = ["token:*", "key:*"]
scopes = ["orders:read"]
tenants = ["*"]
actions = ["GET"]
resources = ["/t/*/orders/**"]

[[rule]]
id = "orders-write"
effect = "allow"
principals = ["token:*", "key:*"]
scopes = ["orders:write"]
tenants = ["*"]
actions = ["POST", "PATCH"]
resources = ["/t/*/orders/**"]
"#;

const STAFF: &str = r#"
layer = "platform"
name = "staff"
version = 1

[[rule]]
id = "staff-read"
effect = "allow"
principals = ["token:t-devlab/*"]
scopes = ["support:read"]
tenants = ["*"]
actions = ["GET"]
resources = ["/t/*/**"]
"#;

const CREDENTIALS: &str = r#"
[credentials.reader]
kind = "root"
tenant = "t-devco"
scopes = ["orders:read"]

[credentials.writer]
kind = "key"
tenant = "t-devco"
name = "pos"
scopes = ["orders:read", "orders:write"]

[credentials.staff]
kind = "root"
tenant = "t-devlab"
sub = "support"
scopes = ["support:read"]
"#;

struct Scratch(PathBuf);

impl Scratch {
    fn new(name: &str) -> Scratch {
        let dir = std::env::temp_dir().join(format!("gk-expect-{}-{}", std::process::id(), name));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("gateway")).unwrap();
        std::fs::create_dir_all(dir.join("policies/tests")).unwrap();
        std::fs::write(dir.join("gateway/routes.toml"), ROUTES).unwrap();
        let s = Scratch(dir);
        s.bundle("tenant", "isolation.v1.toml", ISOLATION);
        s.bundle("route", "orders.v1.toml", ORDERS_V1);
        s
    }

    fn bundle(&self, layer: &str, file: &str, text: &str) {
        let dir = self.0.join("policies").join(layer);
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join(file), text).unwrap();
    }

    fn suite(&self, file: &str, bundle: &str, cases: &str) {
        let text = format!("bundle = \"{}\"\n{}\n{}", bundle, CREDENTIALS, cases);
        std::fs::write(self.0.join("policies/tests").join(file), text).unwrap();
    }

    fn run(&self) -> Report {
        run(&Inputs::for_repo(&self.0))
    }

    fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn case(name: &str, credential: &str, method: &str, path: &str, expect: &str, extra: &str) -> String {
    format!("[[case]]\nname = \"{}\"\ncredential = \"{}\"\nmethod = \"{}\"\npath = \"{}\"\nexpect = \"{}\"\n{}\n", name, credential, method, path, expect, extra)
}

#[test]
fn a_passing_suite() {
    let s = Scratch::new("pass");
    s.suite(
        "orders.toml",
        "route/orders",
        &[
            case("reads its own", "reader", "GET", "/t/t-devco/orders/1", "allow", "rule = \"route/orders:orders-read\""),
            case("not another tenant's", "reader", "GET", "/t/t-devlab/orders/1", "deny", "rule = \"tenant/isolation:deny-other-tenants\""),
        ]
        .concat(),
    );
    let r = s.run();
    assert!(r.ok(), "{}", r);
    assert_eq!(r.cases(), 2);
    assert_eq!(r.suites[0].version, Some(1));
}

#[test]
fn the_newest_version_is_evaluated() {
    let s = Scratch::new("newest");
    let patch = case("patches with the write scope", "writer", "PATCH", "/t/t-devco/orders/1", "allow", "rule = \"route/orders:orders-write\"");
    s.suite("orders.toml", "route/orders", &patch);
    let before = s.run();
    assert!(!before.ok());
    let failure = before.failures().next().unwrap();
    assert!(failure.mismatches[0].contains("expected allow, got deny policy_denied, no rule decides"), "{:?}", failure.mismatches);
    s.bundle("route", "orders.v2.toml", ORDERS_V2);
    let after = s.run();
    assert!(after.ok(), "{}", after);
    assert_eq!(after.suites[0].version, Some(2));
}

#[test]
fn a_write_route_checks_its_scope_before_policy() {
    let s = Scratch::new("scope");
    s.bundle("route", "orders.v2.toml", ORDERS_V2);
    s.suite("orders.toml", "route/orders", &case("no write scope", "reader", "POST", "/t/t-devco/orders", "deny", "code = \"scope_missing\""));
    let r = s.run();
    assert!(r.ok(), "{}", r);
    assert_eq!(r.suites[0].results[0].outcome.code(), Some("scope_missing"));
    assert_eq!(r.suites[0].results[0].outcome.route(), "orders-write");
}

#[test]
fn a_route_refuses_a_kind_it_does_not_take() {
    let s = Scratch::new("kind");
    s.suite("orders.toml", "route/orders", &case("keys do not export", "writer", "GET", "/t/t-devco/orders/bulk/2026", "deny", "code = \"credential_not_accepted\""));
    let r = s.run();
    assert!(r.ok(), "{}", r);
}

#[test]
fn a_platform_allow_is_final() {
    let s = Scratch::new("platform");
    s.bundle("platform", "staff.v1.toml", STAFF);
    s.suite("staff.toml", "platform/staff", &case("staff read any tenant", "staff", "GET", "/t/t-devco/orders/1", "allow", "rule = \"platform/staff:staff-read\""));
    let r = s.run();
    assert!(r.ok(), "{}", r);
    assert_eq!(r.suites[0].results[0].outcome.bundle(), Some("platform/staff@1"));
}

#[test]
fn a_wrong_rule_fails_and_says_what_decided() {
    let s = Scratch::new("rule");
    s.suite("orders.toml", "route/orders", &case("pinned to the wrong rule", "reader", "GET", "/t/t-devlab/orders/1", "deny", "rule = \"route/orders:orders-read\""));
    let r = s.run();
    let f: Vec<_> = r.failures().collect();
    assert_eq!(f.len(), 1);
    assert!(f[0].mismatches[0].contains("by tenant/isolation:deny-other-tenants"), "{:?}", f[0].mismatches);
}

#[test]
fn a_rule_the_newest_version_retired_is_named() {
    let s = Scratch::new("retired");
    s.suite("orders.toml", "route/orders", &case("an old rule", "reader", "GET", "/t/t-devco/orders/1", "allow", "rule = \"route/orders:orders-list\""));
    let r = s.run();
    let f: Vec<_> = r.failures().collect();
    assert!(f[0].mismatches.iter().any(|m| m.contains("which route/orders v1 does not have")), "{:?}", f[0].mismatches);
}

#[test]
fn a_path_no_route_takes_is_a_problem() {
    let s = Scratch::new("noroute");
    s.suite(
        "orders.toml",
        "route/orders",
        &[
            case("nowhere", "reader", "GET", "/t/t-devco/nowhere", "deny", ""),
            case("wrong method", "reader", "DELETE", "/t/t-devco/orders/1", "deny", ""),
        ]
        .concat(),
    );
    let r = s.run();
    assert!(!r.ok());
    assert_eq!(r.problems.len(), 2, "{}", r);
    assert!(r.problems[0].what.contains("no route in gateway/routes.toml matches"));
    assert!(r.problems[1].what.contains("no route takes DELETE"));
}

#[test]
fn a_bundle_file_that_disagrees_with_its_name_is_a_problem() {
    let s = Scratch::new("misnamed");
    s.bundle("route", "orders.v3.toml", ORDERS_V2);
    s.suite("orders.toml", "route/orders", &case("reads its own", "reader", "GET", "/t/t-devco/orders/1", "allow", ""));
    let r = s.run();
    assert!(r.problems.iter().any(|p| p.place == "policies/route/orders.v3.toml" && p.what.contains("says route/orders v2")), "{}", r);
    assert_eq!(r.suites[0].version, Some(1), "the misnamed file is not evaluated");
}

#[test]
fn coverage_names_untested_bundles_and_rules_no_case_decides() {
    let s = Scratch::new("coverage");
    s.bundle("route", "orders.v2.toml", ORDERS_V2);
    s.suite("orders.toml", "route/orders", &case("reads its own", "reader", "GET", "/t/t-devco/orders/1", "allow", ""));
    let r = s.run();
    assert!(r.ok(), "{}", r);
    assert_eq!(r.untested, vec!["tenant/isolation".to_string()]);
    assert_eq!(r.unexercised, vec!["tenant/isolation:deny-other-tenants".to_string(), "route/orders:orders-write".to_string()]);
    let text = r.to_string();
    assert!(text.contains("no suite: tenant/isolation"));
}

#[test]
fn only_runs_the_named_suites() {
    let s = Scratch::new("only");
    s.bundle("platform", "staff.v1.toml", STAFF);
    s.suite("orders.toml", "route/orders", &case("reads its own", "reader", "GET", "/t/t-devco/orders/1", "allow", ""));
    s.suite("staff.toml", "platform/staff", &case("staff read", "staff", "GET", "/t/t-devco/orders/1", "allow", ""));
    let mut inputs = Inputs::for_repo(s.path());
    inputs.only = vec!["staff".to_string()];
    let r = run(&inputs);
    assert_eq!(r.suites.len(), 1);
    assert_eq!(r.suites[0].bundle, "platform/staff");
    assert!(r.unexercised.is_empty(), "coverage is for whole runs only");
}

#[test]
fn suites_can_be_read_from_elsewhere() {
    let s = Scratch::new("elsewhere");
    let other = Scratch::new("elsewhere-suites");
    other.suite("orders.toml", "route/orders", &case("reads its own", "reader", "GET", "/t/t-devco/orders/1", "allow", ""));
    let mut inputs = Inputs::for_repo(s.path());
    inputs.tests = other.path().join("policies/tests");
    let r = run(&inputs);
    assert!(r.ok(), "{}", r);
    assert_eq!(r.cases(), 1);
}
