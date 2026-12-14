//! The registries under gateway/ as the gateway reads them. `gatectl deploy --component config`
//! stores each file as JSON documents (`gk.routes`, `gk.upstreams`, `gk.limit_rules`,
//! `gk.settings`); `gk_core::db::load` reads them back into these types, and a document that does
//! not deserialize fails the whole snapshot rebuild (the gateway keeps the old one and the reload
//! answers `reload_failed`). These tests read the files directly with the same types, so a file the
//! gateway cannot load fails here, at `cargo test`, rather than at the next deploy.
use gk_core::config::{HeadersFile, LimitRule, RouteDef, RouteSettings, UpstreamDef};
use gk_core::ext::Tier;
use serde::Deserialize;
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

fn repo_file(rel: &str) -> String {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..").join(rel);
    std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("{}: {}", path.display(), e))
}

#[derive(Deserialize)]
struct RoutesFile {
    #[serde(flatten)]
    settings: RouteSettings,
    #[serde(default)]
    route: Vec<toml::Value>,
}

#[derive(Deserialize)]
struct UpstreamsFile {
    upstream: Vec<UpstreamDef>,
}

#[derive(Deserialize)]
struct LimitsFile {
    #[serde(default)]
    limiter: Vec<LimitRule>,
}

/// Each route as deploy stores it (a JSON document per `[[route]]`) and as load reads it.
fn routes() -> Vec<RouteDef> {
    let file: RoutesFile = toml::from_str(&repo_file("gateway/routes.toml")).unwrap_or_else(|e| panic!("gateway/routes.toml: {}", e));
    let _settings = file.settings;
    file.route
        .iter()
        .map(|v| {
            let doc = serde_json::to_string(v).unwrap_or_else(|e| panic!("{}", e));
            serde_json::from_str::<RouteDef>(&doc).unwrap_or_else(|e| panic!("a route the gateway cannot load ({}): {}", e, doc))
        })
        .collect()
}

fn upstreams() -> Vec<UpstreamDef> {
    toml::from_str::<UpstreamsFile>(&repo_file("gateway/upstreams.toml")).unwrap_or_else(|e| panic!("gateway/upstreams.toml: {}", e)).upstream
}

fn limits() -> Vec<LimitRule> {
    toml::from_str::<LimitsFile>(&repo_file("gateway/limits.toml")).unwrap_or_else(|e| panic!("gateway/limits.toml: {}", e)).limiter
}

#[test]
fn every_route_loads_and_has_a_unique_id() {
    let rs = routes();
    assert!(!rs.is_empty());
    let mut seen = BTreeSet::new();
    for r in &rs {
        assert!(seen.insert(r.id.clone()), "route id {} twice", r.id);
        assert!(!r.id.is_empty() && r.id.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-'), "{}: ids are kebab-case", r.id);
    }
}

#[test]
fn every_route_is_reached_through_a_declared_upstream() {
    let names: BTreeSet<String> = upstreams().into_iter().map(|u| u.name).collect();
    for r in routes() {
        assert!(names.contains(&r.upstream), "{}: upstream {} is not in gateway/upstreams.toml (the proxy answers upstream_unknown)", r.id, r.upstream);
    }
}

#[test]
fn prefixes_are_absolute_paths_of_plain_or_placeholder_segments() {
    for r in routes() {
        assert!(r.prefix.starts_with('/'), "{}: {}", r.id, r.prefix);
        for seg in r.prefix.trim_matches('/').split('/') {
            assert!(!seg.is_empty(), "{}: an empty segment in {}", r.id, r.prefix);
            let placeholder = seg.starts_with('{') && seg.ends_with('}');
            assert!(placeholder || !seg.contains(['{', '}', '%', '?', '#', '*']), "{}: segment {:?}", r.id, seg);
        }
    }
}

#[test]
fn methods_are_upper_case_http_methods() {
    const KNOWN: [&str; 7] = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"];
    for r in routes() {
        for m in &r.methods {
            assert!(KNOWN.contains(&m.as_str()), "{}: method {}", r.id, m);
        }
    }
}

#[test]
fn the_tenant_comes_from_somewhere_on_every_route_that_takes_a_credential() {
    for r in routes() {
        if r.auth.is_empty() {
            assert_eq!(r.tier, Tier::Public, "{}: a route with no credential is public", r.id);
            continue;
        }
        match r.tenant_from.as_deref() {
            Some("path") => assert!(r.prefix.contains("{tenant}"), "{}", r.id),
            Some("principal") => assert!(!r.prefix.contains("{tenant}"), "{}: a {{tenant}} segment the route ignores", r.id),
            other => panic!("{}: tenant_from {:?}", r.id, other),
        }
    }
}

#[test]
fn public_routes_take_no_credential() {
    for r in routes().into_iter().filter(|r| r.tier == Tier::Public) {
        assert!(r.auth.is_empty(), "{}: a public route that asks for a credential", r.id);
        assert!(r.scope.is_none(), "{}: a public route with a scope", r.id);
    }
}

#[test]
fn a_route_scope_belongs_to_a_write_route_and_is_in_the_catalog() {
    let catalog = repo_file("db/seed/scopes.sql");
    for r in routes() {
        let Some(scope) = &r.scope else { continue };
        assert!(!r.methods.is_empty() && r.methods.iter().all(|m| m != "GET" && m != "HEAD"), "{}: scope on a read (reads are policy's)", r.id);
        assert!(catalog.contains(&format!("('{}'", scope)), "{}: scope {} is not in db/seed/scopes.sql", r.id, scope);
    }
}

#[test]
fn encoded_slash_is_pass_or_absent() {
    for r in routes() {
        assert!(matches!(r.encoded_slash.as_deref(), None | Some("pass")), "{}: encoded_slash {:?}", r.id, r.encoded_slash);
    }
}

#[test]
fn every_upstream_is_used_by_a_route_and_has_a_sane_address() {
    let used: BTreeSet<String> = routes().into_iter().map(|r| r.upstream).collect();
    let mut names = BTreeSet::new();
    for u in upstreams() {
        assert!(names.insert(u.name.clone()), "upstream {} twice", u.name);
        assert!(used.contains(&u.name), "upstream {} is used by no route", u.name);
        assert!(u.connect.parse::<std::net::SocketAddr>().is_ok(), "{}: connect {} is not host:port", u.name, u.connect);
        assert!(u.authority.contains(':') && !u.authority.contains('/'), "{}: authority {}", u.name, u.authority);
        assert!((100..=120_000).contains(&u.timeout_ms), "{}: timeout_ms {}", u.name, u.timeout_ms);
    }
}

#[test]
fn every_limiter_loads_names_itself_once_and_covers_tiers_that_have_routes() {
    let tiers: BTreeSet<&str> = routes().into_iter().map(|r| r.tier.as_str()).collect();
    let mut names = BTreeSet::new();
    for l in limits() {
        assert!(names.insert(l.name.clone()), "limiter {} twice", l.name);
        assert!(!l.tiers.is_empty(), "{}: no tier", l.name);
        assert!(!l.tiers.contains(&Tier::Public), "{}: public routes have no limiters", l.name);
        for t in &l.tiers {
            assert!(tiers.contains(t.as_str()), "{}: tier {} has no route", l.name, t.as_str());
        }
        assert!(l.params.is_object() || l.params.is_null(), "{}: params are a table", l.name);
    }
}

#[test]
fn the_header_contract_passes_back_lower_case_header_names_once_each() {
    let h: HeadersFile = toml::from_str(&repo_file("gateway/headers.toml")).unwrap_or_else(|e| panic!("gateway/headers.toml: {}", e));
    assert!(!h.pass_response.is_empty());
    let mut seen = BTreeSet::new();
    for name in &h.pass_response {
        assert!(seen.insert(name.clone()), "{} twice", name);
        assert_eq!(name, &name.to_ascii_lowercase(), "{}", name);
        assert!(http::HeaderName::from_bytes(name.as_bytes()).is_ok(), "{} is not a header name", name);
        assert!(!name.starts_with("x-gk-"), "{}: the gateway's own headers are never an upstream's to send back", name);
    }
    for hop in ["connection", "transfer-encoding", "set-cookie", "server"] {
        assert!(!seen.contains(hop), "{} must not pass back", hop);
    }
    assert!(seen.contains("content-type"));
}

#[test]
fn tiers_spell_as_the_files_spell_them() {
    #[derive(Deserialize)]
    struct T {
        t: Vec<Tier>,
    }
    let all: T = toml::from_str("t = [\"standard\", \"bulk\", \"legacy\", \"admin\", \"public\"]").unwrap();
    let spelt: Vec<&str> = all.t.iter().map(Tier::as_str).collect();
    assert_eq!(spelt, ["standard", "bulk", "legacy", "admin", "public"]);
    assert!(toml::from_str::<T>("t = [\"Standard\"]").is_err(), "tiers are lower case");
    let by_tier: BTreeMap<&str, usize> = routes().iter().fold(BTreeMap::new(), |mut m, r| {
        *m.entry(r.tier.as_str()).or_default() += 1;
        m
    });
    assert!(by_tier.get("standard").copied().unwrap_or(0) > 0, "{:?}", by_tier);
}
