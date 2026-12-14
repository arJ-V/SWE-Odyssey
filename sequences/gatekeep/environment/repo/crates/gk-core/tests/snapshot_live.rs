//! The snapshot rebuild's input, read from the workstation's database (`bin/gatectl up`, the PG*
//! settings) with `gk_core::db::load`, the gateway's own reader: what `gatectl deploy --component
//! config` stored must be what the repository's files say, and every row must load. Slow and needs
//! the database, so `#[ignore]`d: `cargo test -p gk-core -- --ignored` (runbook release.md). A
//! failure after editing a registry under gateway/ or errors/ usually means the change was not
//! deployed yet.
use gk_core::config::{HeadersFile, RouteDef, UpstreamDef};
use gk_core::error::Taxonomy;
use gk_core::metrics::MetricDecl;
use serde::Deserialize;
use std::collections::BTreeMap;
use std::path::Path;

fn repo_file(rel: &str) -> String {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..").join(rel);
    std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("{}: {}", path.display(), e))
}

#[derive(Deserialize)]
struct Routes {
    #[serde(default)]
    route: Vec<RouteDef>,
}

#[derive(Deserialize)]
struct Upstreams {
    upstream: Vec<UpstreamDef>,
}

#[derive(Deserialize)]
struct Metrics {
    metric: Vec<MetricDecl>,
}

async fn loaded() -> gk_core::config::ConfigRows {
    let client = gk_core::db::connect().await.unwrap_or_else(|e| panic!("the database (PG* settings): {}", e));
    gk_core::db::load(&client).await.unwrap_or_else(|e| panic!("the snapshot cannot be built from the database: {}", e))
}

/// A value as JSON, for comparing what was stored with what the file says.
fn j<T: serde::Serialize>(v: &T) -> serde_json::Value {
    serde_json::to_value(v).unwrap_or(serde_json::Value::Null)
}

#[tokio::test]
#[ignore]
async fn the_deployed_routes_are_the_repositorys_in_order() {
    let rows = loaded().await;
    let file: Routes = toml::from_str(&repo_file("gateway/routes.toml")).unwrap();
    let deployed: Vec<String> = rows.routes.iter().map(|r| r.id.clone()).collect();
    let written: Vec<String> = file.route.iter().map(|r| r.id.clone()).collect();
    assert_eq!(deployed, written, "gk.routes and gateway/routes.toml differ (gatectl deploy --component config)");
    for (d, w) in rows.routes.iter().zip(&file.route) {
        assert_eq!(j(d), j(w), "route {}", d.id);
    }
}

#[tokio::test]
#[ignore]
async fn the_deployed_upstreams_headers_and_metrics_are_the_repositorys() {
    let rows = loaded().await;
    let ups: Upstreams = toml::from_str(&repo_file("gateway/upstreams.toml")).unwrap();
    let by_name = |v: &[UpstreamDef]| v.iter().map(|u| (u.name.clone(), j(u))).collect::<BTreeMap<_, _>>();
    assert_eq!(by_name(&rows.upstreams), by_name(&ups.upstream), "gk.upstreams");
    let headers: HeadersFile = toml::from_str(&repo_file("gateway/headers.toml")).unwrap();
    assert_eq!(rows.headers.pass_response, headers.pass_response, "the header contract as deployed");
    let metrics: Metrics = toml::from_str(&repo_file("gateway/metrics.toml")).unwrap();
    let names = |v: &[MetricDecl]| v.iter().map(|m| (m.name.clone(), (m.kind.clone(), m.labels.clone()))).collect::<BTreeMap<_, _>>();
    assert_eq!(names(&rows.metrics), names(&metrics.metric), "the metrics registry as deployed");
}

#[tokio::test]
#[ignore]
async fn the_deployed_taxonomy_is_the_repositorys() {
    let rows = loaded().await;
    let file: Taxonomy = toml::from_str(&repo_file("errors/taxonomy.toml")).unwrap();
    assert_eq!(j(&rows.taxonomy), j(&file), "errors/taxonomy.toml as deployed");
}

#[tokio::test]
#[ignore]
async fn the_deployed_limiters_are_the_repositorys_and_keys_load_active_first() {
    let rows = loaded().await;
    let file: toml::Value = toml::from_str(&repo_file("gateway/limits.toml")).unwrap();
    let written: Vec<&str> = file.get("limiter").and_then(|l| l.as_array()).into_iter().flatten().filter_map(|l| l.get("name")?.as_str()).collect();
    let deployed: Vec<&str> = rows.limits.iter().map(|l| l.name.as_str()).collect();
    assert_eq!(deployed, written, "gk.limit_rules and gateway/limits.toml differ");
    for (tenant, keys) in &rows.verify_keys {
        assert!(!keys.is_empty(), "{}: a tenant with an entry verifies with some key", tenant);
        if let Some(active) = rows.token_keys.get(tenant) {
            assert_eq!(keys.first(), Some(active), "{}: the active key is tried first", tenant);
        }
    }
    assert!(!rows.scopes.is_empty(), "the scope catalog (db/seed/scopes.sql) is loaded");
}
