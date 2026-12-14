//! The observability files held to each other before a deploy (runbook alerts.md, "Rules"):
//! gateway/metrics.toml keeps the naming rules, every rule of deploy/alerts.toml names a declared
//! metric with its labels and a section of docs/runbooks/alerts.md, every alert section of the
//! runbook is a rule, and docs/runbooks/dashboards.md names only declared metrics.
use gk_core::metrics::alerts::{anchors, AlertsFile};
use gk_core::metrics::catalog::Catalog;
use std::collections::BTreeSet;
use std::path::PathBuf;

fn repo() -> PathBuf {
    match std::env::var("GK_REPO") {
        Ok(r) => PathBuf::from(r),
        Err(_) => PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."),
    }
}

fn read(rel: &str) -> String {
    std::fs::read_to_string(repo().join(rel)).unwrap_or_else(|e| panic!("{}: {}", rel, e))
}

fn catalog() -> Catalog {
    Catalog::parse(&read("gateway/metrics.toml")).unwrap_or_else(|e| panic!("{}", e))
}

fn alerts() -> AlertsFile {
    AlertsFile::parse(&read("deploy/alerts.toml")).unwrap_or_else(|e| panic!("{}", e))
}

/// Metric names a Markdown file writes in backticks (`gk_requests_total`, `gk_x{label="v"}`),
/// leaving out Rust paths (`gk_core::metrics`).
fn metrics_named(markdown: &str) -> BTreeSet<String> {
    markdown
        .split('`')
        .skip(1)
        .step_by(2)
        .filter(|span| span.starts_with("gk_") && !span.contains("::"))
        .map(|span| span.split(|c: char| !(c.is_ascii_alphanumeric() || c == '_')).next().unwrap_or("").to_string())
        .collect()
}

#[test]
fn the_registry_keeps_its_rules() {
    assert_eq!(catalog().lint(), Vec::<String>::new());
}

#[test]
fn every_alert_names_a_declared_metric_and_a_runbook_section() {
    let runbook = read("docs/runbooks/alerts.md");
    let known = anchors(&runbook);
    let (problems, waiting) = alerts().check(&catalog(), Some(&known));
    assert!(problems.is_empty(), "deploy/alerts.toml:\n{}", problems.join("\n"));
    for w in waiting {
        println!("pending: {}", w);
    }
}

#[test]
fn every_alert_section_of_the_runbook_is_a_rule() {
    let names: BTreeSet<String> = alerts().alert.iter().map(|a| a.name.clone()).collect();
    let runbook = read("docs/runbooks/alerts.md");
    let sections: BTreeSet<String> = runbook.lines().filter_map(|l| l.strip_prefix("### ")).map(|h| h.trim().to_string()).collect();
    let orphans: Vec<_> = sections.difference(&names).collect();
    assert!(orphans.is_empty(), "alerts.md has sections for rules deploy/alerts.toml does not have: {:?}", orphans);
}

#[test]
fn the_runbooks_name_only_declared_metrics() {
    let declared: BTreeSet<String> = catalog().names().into_iter().map(String::from).collect();
    let pending: BTreeSet<String> = alerts().alert.iter().filter(|a| a.pending.is_some()).map(|a| a.metric.clone()).collect();
    for rel in ["docs/runbooks/dashboards.md", "docs/runbooks/alerts.md"] {
        let named = metrics_named(&read(rel));
        assert!(!named.is_empty(), "{} names no metric", rel);
        let unknown: Vec<_> = named.iter().filter(|m| !declared.contains(*m) && !pending.contains(*m)).collect();
        assert!(unknown.is_empty(), "{} names metrics gateway/metrics.toml does not declare: {:?}", rel, unknown);
    }
}

#[test]
fn every_rule_renders_as_promql() {
    for a in alerts().alert {
        let expr = a.expr();
        assert!(expr.contains(&a.metric), "{}: {}", a.name, expr);
        assert!(expr.contains(&format!("> {}", a.above)), "{}: {}", a.name, expr);
    }
}
