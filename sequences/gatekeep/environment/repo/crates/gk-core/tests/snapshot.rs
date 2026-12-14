//! The configuration snapshot (ADR 0001): what a rebuild makes of the rows, how a request finds its
//! route in it, and what installing a new one does to requests already holding the old one.
//!
//! Routes here are written as gateway/routes.toml writes them and read with the gateway's own
//! `RouteDef`, the way `gatectl deploy --component config` stores them and `db::load` reads them
//! back. The last tests run the repository's own routes.toml through the same lookup.
use gk_core::config::{ConfigRows, RouteDef, UpstreamDef};
use gk_core::snapshot::{self, capture, prefix_len, RouteLookup, Snapshot};
use serde::Deserialize;
use std::path::Path;
use std::sync::{Arc, Mutex};

/// Tests that install a snapshot share the process's one cell; they take this first.
static CELL: Mutex<()> = Mutex::new(());

#[derive(Deserialize)]
struct RoutesFile {
    #[serde(default)]
    route: Vec<RouteDef>,
}

#[derive(Deserialize)]
struct UpstreamsFile {
    #[serde(default)]
    upstream: Vec<UpstreamDef>,
}

fn routes(text: &str) -> Vec<RouteDef> {
    toml::from_str::<RoutesFile>(text).unwrap_or_else(|e| panic!("routes: {}", e)).route
}

const ROUTES: &str = r#"
[[route]]
id = "ping"
prefix = "/ping"
upstream = "admin-svc"
tier = "public"
methods = ["GET"]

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
methods = ["POST", "PUT", "PATCH", "DELETE"]
auth = ["token", "key"]
tenant_from = "path"
scope = "orders:write"

[[route]]
id = "files"
prefix = "/t/{tenant}/files"
upstream = "files-svc"
tier = "standard"
methods = ["GET"]
auth = ["token", "key"]
tenant_from = "path"

[[route]]
id = "files-bulk"
prefix = "/t/{tenant}/files/bulk/"
upstream = "files-svc"
tier = "bulk"
methods = ["GET"]
auth = ["token"]
tenant_from = "path"

[[route]]
id = "everything"
prefix = "/x"
upstream = "admin-svc"
tier = "admin"
"#;

fn snap(generation: u64) -> Snapshot {
    let mut rows = ConfigRows::default();
    rows.routes = routes(ROUTES);
    rows.upstreams = vec![
        UpstreamDef { name: "orders-svc".into(), authority: "orders-svc.internal:9001".into(), connect: "127.0.0.1:9001".into(), timeout_ms: 2000 },
        UpstreamDef { name: "files-svc".into(), authority: "files-svc.internal:9003".into(), connect: "127.0.0.1:9003".into(), timeout_ms: 60000 },
    ];
    Snapshot::from_rows(generation, rows)
}

/// The route id and resource tenant a lookup found, or what it answered instead.
fn found(s: &Snapshot, path: &str, method: &str) -> String {
    match s.lookup(path, method) {
        RouteLookup::Found { route, resource_tenant } => match resource_tenant {
            Some(t) => format!("{} for {}", route.id, t),
            None => route.id.clone(),
        },
        RouteLookup::MethodNotAllowed => "method not allowed".into(),
        RouteLookup::NotFound => "not found".into(),
    }
}

#[test]
fn a_request_takes_its_routes_prefix_and_everything_below_it() {
    let s = snap(1);
    assert_eq!(found(&s, "/t/t-devco/orders", "GET"), "orders for t-devco");
    assert_eq!(found(&s, "/t/t-devco/orders/1", "GET"), "orders for t-devco");
    assert_eq!(found(&s, "/t/t-devco/orders/1/lines/2", "GET"), "orders for t-devco");
    assert_eq!(found(&s, "/ping", "GET"), "ping");
}

#[test]
fn prefixes_match_whole_segments() {
    let s = snap(1);
    assert_eq!(found(&s, "/t/t-devco/orders-archive/1", "GET"), "not found");
    assert_eq!(found(&s, "/t/t-devco/order", "GET"), "not found");
    assert_eq!(found(&s, "/pingx", "GET"), "not found");
    assert_eq!(found(&s, "/t/t-devco", "GET"), "not found", "shorter than every prefix under /t");
}

#[test]
fn the_longest_prefix_wins_whatever_the_file_order() {
    let s = snap(1);
    assert_eq!(found(&s, "/t/t-devco/files/a.csv", "GET"), "files for t-devco");
    assert_eq!(found(&s, "/t/t-devco/files/bulk/export", "GET"), "files-bulk for t-devco");
    assert_eq!(found(&s, "/t/t-devco/files/bulk", "GET"), "files-bulk for t-devco", "a trailing / on a prefix is not a segment");
    let mut reversed = routes(ROUTES);
    reversed.reverse();
    let mut rows = ConfigRows::default();
    rows.routes = reversed;
    let r = Snapshot::from_rows(1, rows);
    assert_eq!(found(&r, "/t/t-devco/files/bulk/export", "GET"), "files-bulk for t-devco");
    assert_eq!(found(&r, "/t/t-devco/files/a.csv", "GET"), "files for t-devco");
}

#[test]
fn the_method_chooses_between_routes_with_one_prefix() {
    let s = snap(1);
    assert_eq!(found(&s, "/t/t-devco/orders/1", "GET"), "orders for t-devco");
    assert_eq!(found(&s, "/t/t-devco/orders/1", "POST"), "orders-write for t-devco");
    assert_eq!(found(&s, "/t/t-devco/orders/1", "delete"), "orders-write for t-devco", "methods compare without case");
}

#[test]
fn a_path_some_route_matches_without_its_method_is_not_allowed() {
    let s = snap(1);
    assert_eq!(found(&s, "/t/t-devco/files/a.csv", "POST"), "method not allowed");
    assert_eq!(found(&s, "/ping", "HEAD"), "method not allowed");
    assert_eq!(found(&s, "/nowhere", "POST"), "not found", "no route matches the path at all");
}

#[test]
fn a_method_on_a_shorter_route_beats_method_not_allowed_on_a_longer_one() {
    let s = snap(1);
    // files-bulk takes GET only; files takes GET only too, so a POST below bulk/ has no route.
    assert_eq!(found(&s, "/t/t-devco/files/bulk/x", "POST"), "method not allowed");
    let extra = r#"
[[route]]
id = "files-upload"
prefix = "/t/{tenant}/files"
upstream = "files-svc"
tier = "standard"
methods = ["POST"]
"#;
    let mut rows = ConfigRows::default();
    rows.routes = routes(ROUTES);
    rows.routes.extend(routes(extra));
    let s = Snapshot::from_rows(1, rows);
    assert_eq!(found(&s, "/t/t-devco/files/bulk/x", "POST"), "files-upload for t-devco");
}

#[test]
fn a_route_with_no_methods_takes_every_method() {
    let s = snap(1);
    for m in ["GET", "POST", "PUT", "DELETE", "OPTIONS"] {
        assert_eq!(found(&s, "/x/anything", m), "everything", "{}", m);
    }
}

#[test]
fn a_placeholder_is_one_non_empty_segment() {
    assert_eq!(prefix_len("/t/{tenant}/orders", "/t/t-devco/orders/9"), Some(3));
    assert_eq!(prefix_len("/t/{tenant}/orders", "/t//orders"), None);
    assert_eq!(prefix_len("/t/{tenant}/orders", "/t/t-devco"), None);
    assert_eq!(prefix_len("/t/{tenant}/orders/", "/t/t-devco/orders"), Some(3));
    assert_eq!(prefix_len("/ping", "/ping/"), Some(1));
}

#[test]
fn the_resource_tenant_is_the_placeholders_segment() {
    assert_eq!(capture("/t/{tenant}/orders", "/t/t-devlab/orders/1", "tenant"), Some("t-devlab".into()));
    assert_eq!(capture("/t/{tenant}/orders", "/t/t-devlab/orders/1", "item"), None);
    assert_eq!(capture("/ping", "/ping", "tenant"), None);
    let s = snap(1);
    match s.lookup("/ping", "GET") {
        RouteLookup::Found { resource_tenant, .. } => assert_eq!(resource_tenant, None, "a route with no {{tenant}} names none"),
        _ => panic!("ping"),
    }
}

#[test]
fn a_rebuild_keys_upstreams_by_name_and_keeps_every_route_in_file_order() {
    let s = snap(4);
    assert_eq!(s.generation, 4);
    let ids: Vec<&str> = s.routes.iter().map(|r| r.id.as_str()).collect();
    assert_eq!(ids, ["ping", "orders", "orders-write", "files", "files-bulk", "everything"]);
    assert_eq!(s.upstreams.keys().map(String::as_str).collect::<Vec<_>>(), ["files-svc", "orders-svc"]);
    assert_eq!(s.upstreams["files-svc"].timeout_ms, 60000);
    assert_eq!(s.rows.routes.len(), s.routes.len(), "the rows stay beside what was built of them");
}

#[test]
fn an_upstream_without_a_timeout_waits_two_seconds() {
    let up: UpstreamsFile = toml::from_str("[[upstream]]\nname = \"a\"\nauthority = \"a.internal:1\"\nconnect = \"127.0.0.1:1\"\n").unwrap();
    assert_eq!(up.upstream[0].timeout_ms, 2000);
}

#[test]
fn parts_are_found_by_name_and_type() {
    let mut s = snap(1);
    s.parts.insert("limits", Arc::new(vec![1u32, 2, 3]));
    s.parts.insert("policy", Arc::new(String::from("compiled")));
    assert_eq!(s.part::<Vec<u32>>("limits").as_deref(), Some(&vec![1, 2, 3]));
    assert_eq!(s.part::<String>("policy").as_deref().map(String::as_str), Some("compiled"));
    assert!(s.part::<String>("limits").is_none(), "a part of another type is not found");
    assert!(s.part::<String>("nothing").is_none());
}

#[test]
fn an_empty_snapshot_routes_nothing() {
    let s = Snapshot::empty();
    assert_eq!(s.generation, 0);
    assert_eq!(found(&s, "/ping", "GET"), "not found");
    assert!(s.parts.is_empty());
}

#[test]
fn installing_replaces_the_current_snapshot_and_requests_in_flight_keep_theirs() {
    let _one = CELL.lock().unwrap_or_else(|p| p.into_inner());
    let before = snapshot::current().generation;
    assert_eq!(snapshot::install(snap(before + 1)), before + 1);
    let in_flight = snapshot::current();
    assert_eq!(in_flight.generation, before + 1);
    let mut rows = ConfigRows::default();
    rows.routes = routes(ROUTES).into_iter().filter(|r| r.id != "orders").collect();
    snapshot::install(Snapshot::from_rows(before + 2, rows));
    assert_eq!(found(&in_flight, "/t/t-devco/orders/1", "GET"), "orders for t-devco", "a request reads the snapshot it started with");
    let now = snapshot::current();
    assert_eq!(now.generation, before + 2);
    assert_eq!(found(&now, "/t/t-devco/orders/1", "GET"), "method not allowed", "the next request reads the new one");
}

#[test]
fn readers_see_whole_snapshots_while_another_thread_installs() {
    let _one = CELL.lock().unwrap_or_else(|p| p.into_inner());
    let base = snapshot::current().generation + 1;
    snapshot::install(snap(base));
    let writer = std::thread::spawn(move || {
        for g in 1..=200 {
            snapshot::install(snap(base + g));
        }
    });
    let mut last = 0;
    for _ in 0..2000 {
        let s = snapshot::current();
        assert!(s.generation >= last, "generations only move forward");
        assert_eq!(s.routes.len(), 6, "a snapshot is installed whole");
        last = s.generation;
    }
    writer.join().unwrap();
    assert_eq!(snapshot::current().generation, base + 200);
}

// The repository's own routes.toml, as the gateway will look it up.

fn repo_file(rel: &str) -> String {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..").join(rel);
    std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("{}: {}", path.display(), e))
}

/// A concrete path under a prefix: each `{x}` becomes `x-1`.
fn instance(prefix: &str) -> String {
    prefix
        .split('/')
        .map(|s| if s.starts_with('{') && s.ends_with('}') { format!("{}-1", &s[1..s.len() - 1]) } else { s.to_string() })
        .collect::<Vec<_>>()
        .join("/")
}

#[test]
fn every_route_of_the_repository_is_the_one_its_own_prefix_and_methods_find() {
    let defs = routes(&repo_file("gateway/routes.toml"));
    assert!(!defs.is_empty());
    let mut rows = ConfigRows::default();
    rows.routes = defs.clone();
    let s = Snapshot::from_rows(1, rows);
    for r in &defs {
        let methods: Vec<String> = if r.methods.is_empty() { vec!["GET".into(), "POST".into()] } else { r.methods.clone() };
        for m in methods {
            let own_level = instance(r.prefix.trim_end_matches('/'));
            // A longer prefix may take what lies below this one, never the prefix's own level.
            let own = match s.lookup(&own_level, &m) {
                RouteLookup::Found { route, .. } => route.id.clone(),
                _ => String::new(),
            };
            assert_eq!(own, r.id, "{} {}: another route takes this route's own prefix", m, r.prefix);
            let below = format!("{}/probe", own_level);
            assert!(matches!(s.lookup(&below, &m), RouteLookup::Found { .. }), "{} {}: nothing below the prefix routes", m, below);
        }
    }
}

#[test]
fn every_tenant_route_of_the_repository_captures_its_tenant() {
    let defs = routes(&repo_file("gateway/routes.toml"));
    let mut rows = ConfigRows::default();
    rows.routes = defs.clone();
    let s = Snapshot::from_rows(1, rows);
    for r in defs.iter().filter(|r| r.tenant_from.as_deref() == Some("path")) {
        assert!(r.prefix.contains("{tenant}"), "{}: tenant_from = \"path\" needs a {{tenant}} segment", r.id);
        let m = r.methods.first().cloned().unwrap_or_else(|| "GET".into());
        match s.lookup(&instance(r.prefix.trim_end_matches('/')), &m) {
            RouteLookup::Found { resource_tenant, .. } => assert_eq!(resource_tenant.as_deref(), Some("tenant-1"), "{}", r.id),
            _ => panic!("{}: its own prefix does not route", r.id),
        }
    }
}
