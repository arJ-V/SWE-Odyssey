//! A rule's conditions (ADR 0003), one at a time. Bundles in policies/ and the bundles pushed to
//! production are written against these matchers, and `gatectl check-policy` and the policy tests
//! (policies/tests/) assume the same meanings, so a change of meaning changes what every deployed
//! rule decides. Patterns:
//!
//! - principals: `<kind>:*`, `<kind>:<tenant>/*`, `<kind>:<tenant>/<name or jti>`;
//! - tenants: `*`, `$own`, `$other`, or a tenant id, against the resource tenant;
//! - actions: `*` or a method;
//! - resources: canonical paths where `*` is one segment and a final `**` is zero or more.
use gk_policy::conditions::{action_matches, pattern_reaches_route, principal_matches, resource_matches, tenant_matches};

#[test]
fn a_kind_wildcard_takes_every_credential_of_the_kind() {
    assert!(principal_matches("token:*", "token", "t-devco/j-1"));
    assert!(principal_matches("key:*", "key", "t-platform/sync"));
    assert!(!principal_matches("token:*", "key", "t-devco/sync"));
    assert!(!principal_matches("key:*", "token", "t-devco/j-1"));
}

#[test]
fn a_tenant_wildcard_takes_that_tenants_credentials_only() {
    assert!(principal_matches("token:t-devco/*", "token", "t-devco/j-1"));
    assert!(!principal_matches("token:t-devco/*", "token", "t-devlab/j-1"));
    assert!(!principal_matches("token:t-dev/*", "token", "t-devco/j-1"), "a tenant id is matched whole");
    assert!(!principal_matches("token:t-devco/*", "key", "t-devco/sync"));
}

#[test]
fn a_named_credential_is_matched_exactly() {
    assert!(principal_matches("key:t-platform/sync", "key", "t-platform/sync"));
    assert!(!principal_matches("key:t-platform/sync", "key", "t-platform/sync-2"));
    assert!(!principal_matches("key:t-platform/sync", "key", "t-platform/SYNC"));
    assert!(!principal_matches("key:t-platform/sync", "key", "t-devco/sync"));
}

#[test]
fn a_principal_pattern_without_a_kind_matches_nothing() {
    for p in ["*", "t-devco/*", "", "token", "token*"] {
        assert!(!principal_matches(p, "token", "t-devco/j-1"), "{:?}", p);
    }
}

#[test]
fn tenant_patterns_compare_the_resource_tenant_with_the_credentials() {
    assert!(tenant_matches("*", "t-devlab", "t-devco"));
    assert!(tenant_matches("$own", "t-devco", "t-devco"));
    assert!(!tenant_matches("$own", "t-devlab", "t-devco"));
    assert!(tenant_matches("$other", "t-devlab", "t-devco"));
    assert!(!tenant_matches("$other", "t-devco", "t-devco"));
    assert!(tenant_matches("t-devlab", "t-devlab", "t-devco"));
    assert!(!tenant_matches("t-devlab", "t-devco", "t-devco"));
}

#[test]
fn own_and_other_split_every_request_in_two() {
    for (res, own) in [("t-a", "t-a"), ("t-a", "t-b"), ("t-b", "t-a")] {
        assert!(tenant_matches("$own", res, own) != tenant_matches("$other", res, own), "{} {}", res, own);
    }
}

#[test]
fn actions_are_methods_without_case_or_any() {
    assert!(action_matches("*", "DELETE"));
    assert!(action_matches("GET", "GET"));
    assert!(action_matches("get", "GET"));
    assert!(!action_matches("GET", "HEAD"), "HEAD is its own method");
    assert!(!action_matches("POST", "PUT"));
}

#[test]
fn a_star_is_exactly_one_segment() {
    assert!(resource_matches("/t/*/orders", "/t/t-devco/orders"));
    assert!(!resource_matches("/t/*/orders", "/t/t-devco/orders/1"));
    assert!(!resource_matches("/t/*/orders", "/t/orders"));
    assert!(resource_matches("/t/*/orders/*", "/t/t-devco/orders/1"));
    assert!(!resource_matches("/t/*/orders/*", "/t/t-devco/orders/1/lines"));
}

#[test]
fn a_double_star_takes_everything_below_including_nothing() {
    assert!(resource_matches("/t/*/orders/**", "/t/t-devco/orders"));
    assert!(resource_matches("/t/*/orders/**", "/t/t-devco/orders/1"));
    assert!(resource_matches("/t/*/orders/**", "/t/t-devco/orders/1/lines/2"));
    assert!(!resource_matches("/t/*/orders/**", "/t/t-devco/orders-archive/1"));
    assert!(resource_matches("/**", "/anything/at/all"));
}

#[test]
fn literal_segments_match_whole_and_with_case() {
    assert!(resource_matches("/legacy/reports/**", "/legacy/reports/q3"));
    assert!(!resource_matches("/legacy/reports/**", "/legacy/report/q3"));
    assert!(!resource_matches("/t/*/orders/**", "/t/t-devco/ORDERS/1"), "paths keep their case (ADR 0004)");
}

#[test]
fn a_trailing_slash_is_an_empty_last_segment() {
    assert!(!resource_matches("/t/*/orders", "/t/t-devco/orders/"));
    assert!(resource_matches("/t/*/orders/*", "/t/t-devco/orders/"));
    assert!(resource_matches("/t/*/orders/**", "/t/t-devco/orders/"));
}

#[test]
fn a_resource_reaches_a_route_when_some_path_it_matches_lies_under_the_prefix() {
    assert!(pattern_reaches_route("/t/*/orders/**", "/t/{tenant}/orders"));
    assert!(pattern_reaches_route("/t/*/orders/1", "/t/{tenant}/orders"));
    assert!(pattern_reaches_route("/t/t-devco/orders/**", "/t/{tenant}/orders"), "a literal tenant is under the placeholder");
    assert!(pattern_reaches_route("/t/*/**", "/t/{tenant}/orders"));
    assert!(pattern_reaches_route("/**", "/legacy/reports"));
    assert!(!pattern_reaches_route("/t/*/invoices/**", "/t/{tenant}/orders"));
    assert!(!pattern_reaches_route("/t/*", "/t/{tenant}/orders"), "above the prefix, nothing it matches is routed there");
    assert!(pattern_reaches_route("/t/*/files/bulk/**", "/t/{tenant}/files/"), "a trailing / on a prefix is ignored");
}

#[test]
fn what_reaches_a_route_and_what_matches_a_request_agree() {
    // Every concrete path below a prefix that a pattern matches is evidence the pattern reaches it.
    let prefix = "/t/{tenant}/files";
    for (pattern, path) in [
        ("/t/*/files/**", "/t/t-devco/files/a.csv"),
        ("/t/*/files/*", "/t/t-devco/files/a.csv"),
        ("/t/t-devco/files/**", "/t/t-devco/files"),
        ("/t/*/files/bulk/**", "/t/t-devco/files/bulk/x"),
    ] {
        assert!(resource_matches(pattern, path), "{} {}", pattern, path);
        assert!(pattern_reaches_route(pattern, prefix), "{} {}", pattern, prefix);
    }
}
