//! The metrics registry (C5): series exist only for what gateway/metrics.toml declares, with
//! exactly the declared labels, and `GET /admin/metrics` renders them as Prometheus text. Every
//! snapshot rebuild re-declares from the deployed registry and existing series keep counting, so
//! a reload never resets a counter (alerts' `increase` relies on that, deploy/alerts.toml).
//!
//! The registry is the process's: the tests here take one lock and declare what they need.
use gk_core::metrics::scrape::Scrape;
use gk_core::metrics::{self, counter, declare_all, exposition, gauge, MetricDecl};
use std::sync::{Mutex, MutexGuard};

static ONE: Mutex<()> = Mutex::new(());

fn one() -> MutexGuard<'static, ()> {
    ONE.lock().unwrap_or_else(|p| p.into_inner())
}

fn decl(name: &str, kind: &str, labels: &[&str]) -> MetricDecl {
    MetricDecl { name: name.into(), kind: kind.into(), labels: labels.iter().map(|l| l.to_string()).collect(), help: format!("{} for tests.", name) }
}

fn declared() -> Vec<MetricDecl> {
    vec![
        decl("t_requests_total", "counter", &["status"]),
        decl("t_refusals_total", "counter", &["limiter", "tier"]),
        decl("t_generation", "gauge", &[]),
    ]
}

#[test]
fn an_undeclared_name_has_no_series() {
    let _g = one();
    declare_all(&declared());
    assert!(counter("t_not_declared_total", &[]).is_none());
    assert!(gauge("t_not_declared", &[]).is_none());
}

#[test]
fn labels_must_be_exactly_the_declared_ones() {
    let _g = one();
    declare_all(&declared());
    assert!(counter("t_requests_total", &[("status", "200")]).is_some());
    assert!(counter("t_requests_total", &[]).is_none(), "a label missing");
    assert!(counter("t_requests_total", &[("status", "200"), ("route", "orders")]).is_none(), "a label more");
    assert!(counter("t_requests_total", &[("code", "200")]).is_none(), "another label");
    assert!(counter("t_refusals_total", &[("tier", "bulk"), ("limiter", "admin_window")]).is_some(), "in any order");
}

#[test]
fn the_kind_must_be_the_declared_one() {
    let _g = one();
    declare_all(&declared());
    assert!(gauge("t_requests_total", &[("status", "200")]).is_none(), "a counter is not a gauge");
    assert!(counter("t_generation", &[]).is_none(), "a gauge is not a counter");
    assert!(gauge("t_generation", &[]).is_some());
}

#[test]
fn one_name_and_label_set_is_one_series() {
    let _g = one();
    declare_all(&declared());
    let a = counter("t_requests_total", &[("status", "401")]).unwrap();
    let b = counter("t_requests_total", &[("status", "401")]).unwrap();
    let other = counter("t_requests_total", &[("status", "402")]).unwrap();
    let start = a.get();
    a.inc();
    b.add(2);
    assert_eq!(a.get(), start + 3);
    assert_eq!(b.get(), start + 3);
    assert_eq!(other.get(), 0);
}

#[test]
fn a_gauge_is_set() {
    let _g = one();
    declare_all(&declared());
    let g = gauge("t_generation", &[]).unwrap();
    g.set(7);
    g.set(3);
    assert_eq!(gauge("t_generation", &[]).unwrap().get(), 3);
}

#[test]
fn a_redeclaration_keeps_what_was_counted() {
    let _g = one();
    declare_all(&declared());
    let c = counter("t_refusals_total", &[("limiter", "x"), ("tier", "standard")]).unwrap();
    let before = c.get();
    c.add(5);
    declare_all(&declared());
    assert_eq!(counter("t_refusals_total", &[("limiter", "x"), ("tier", "standard")]).unwrap().get(), before + 5);
}

#[test]
fn a_metric_no_longer_declared_makes_no_new_series_and_is_not_rendered() {
    let _g = one();
    declare_all(&declared());
    counter("t_requests_total", &[("status", "500")]).unwrap().inc();
    declare_all(&declared()[1..]);
    assert!(counter("t_requests_total", &[("status", "500")]).is_none());
    assert!(!exposition().contains("t_requests_total"), "{}", exposition());
    declare_all(&declared());
    assert!(exposition().contains("t_requests_total{status=\"500\"}"), "back once declared again");
}

#[test]
fn the_exposition_is_prometheus_text_with_help_and_type_for_every_declared_metric() {
    let _g = one();
    declare_all(&declared());
    counter("t_requests_total", &[("status", "204")]).unwrap().inc();
    gauge("t_generation", &[]).unwrap().set(11);
    let text = exposition();
    for d in declared() {
        assert!(text.contains(&format!("# HELP {} {}\n", d.name, d.help)), "{}: {}", d.name, text);
        assert!(text.contains(&format!("# TYPE {} {}\n", d.name, d.kind)), "{}: {}", d.name, text);
    }
    assert!(text.contains("\nt_generation 11\n"), "{}", text);
    let scrape = Scrape::parse(&text).unwrap_or_else(|e| panic!("{}\n{}", e, text));
    let v: f64 = scrape
        .samples
        .iter()
        .filter(|s| s.name == "t_requests_total" && s.labels.get("status").map(String::as_str) == Some("204"))
        .map(|s| s.value)
        .sum();
    assert!(v >= 1.0, "{}", text);
}

#[test]
fn a_metric_declared_with_no_series_yet_is_rendered_with_no_samples() {
    let _g = one();
    let mut d = declared();
    d.push(decl("t_quiet_total", "counter", &["x"]));
    declare_all(&d);
    let text = exposition();
    assert!(text.contains("# TYPE t_quiet_total counter\n"));
    assert!(!text.lines().any(|l| l.starts_with("t_quiet_total")), "{}", text);
}

#[test]
fn the_repositorys_registry_reads_as_the_snapshot_reads_it() {
    // gk_core::db::load reads the deployed registry as `{ "metric": [MetricDecl] }`.
    #[derive(serde::Deserialize)]
    struct Doc {
        metric: Vec<MetricDecl>,
    }
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../gateway/metrics.toml");
    let text = std::fs::read_to_string(&path).unwrap();
    let doc: Doc = toml::from_str(&text).unwrap_or_else(|e| panic!("gateway/metrics.toml: {}", e));
    assert!(!doc.metric.is_empty());
    let _g = one();
    declare_all(&doc.metric);
    for m in &doc.metric {
        let labels: Vec<(&str, &str)> = m.labels.iter().map(|l| (l.as_str(), "v")).collect();
        let made = match m.kind.as_str() {
            "counter" => metrics::counter(&m.name, &labels),
            "gauge" => metrics::gauge(&m.name, &labels),
            other => panic!("{}: kind {} is neither counter nor gauge", m.name, other),
        };
        assert!(made.is_some(), "{}: no series for its declared labels", m.name);
    }
}
