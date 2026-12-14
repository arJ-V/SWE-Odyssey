//! Metrics (C5): declared in gateway/metrics.toml (deployed with the config component) and created
//! only through this module. A series for an undeclared name, or with labels other than the
//! declared ones, is never created. Rendered as Prometheus text on `GET /admin/metrics`.
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::fmt::Write;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, OnceLock};

pub mod alerts;
pub mod catalog;
pub mod inflight;
pub mod scrape;

#[derive(Debug, Deserialize, Serialize, Clone)]
pub struct MetricDecl {
    pub name: String,
    pub kind: String,
    #[serde(default)]
    pub labels: Vec<String>,
    #[serde(default)]
    pub help: String,
}

#[derive(Default)]
struct Registry {
    decls: BTreeMap<String, MetricDecl>,
    series: BTreeMap<(String, Vec<(String, String)>), Arc<AtomicU64>>,
}

static REGISTRY: OnceLock<Mutex<Registry>> = OnceLock::new();

fn reg() -> &'static Mutex<Registry> {
    REGISTRY.get_or_init(|| Mutex::new(Registry::default()))
}

/// Replace the declarations (every snapshot rebuild); existing series keep their values.
pub fn declare_all(decls: &[MetricDecl]) {
    if let Ok(mut r) = reg().lock() {
        r.decls = decls.iter().map(|d| (d.name.clone(), d.clone())).collect();
    }
}

#[derive(Clone)]
pub struct Counter(Arc<AtomicU64>);

impl Counter {
    pub fn inc(&self) {
        self.0.fetch_add(1, Ordering::Relaxed);
    }
    pub fn add(&self, n: u64) {
        self.0.fetch_add(n, Ordering::Relaxed);
    }
    pub fn set(&self, n: u64) {
        self.0.store(n, Ordering::Relaxed);
    }
    pub fn get(&self) -> u64 {
        self.0.load(Ordering::Relaxed)
    }
}

fn series(name: &str, kind: &str, labels: &[(&str, &str)]) -> Option<Counter> {
    let mut r = reg().lock().ok()?;
    let decl = r.decls.get(name)?.clone();
    if decl.kind != kind || decl.labels.len() != labels.len() || labels.iter().any(|(k, _)| !decl.labels.iter().any(|l| l == k)) {
        return None;
    }
    let key = (name.to_string(), labels.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect::<Vec<_>>());
    Some(Counter(r.series.entry(key).or_insert_with(|| Arc::new(AtomicU64::new(0))).clone()))
}

/// A counter series; None when the name and labels are not declared in gateway/metrics.toml.
pub fn counter(name: &str, labels: &[(&str, &str)]) -> Option<Counter> {
    series(name, "counter", labels)
}

/// A gauge series (set, not added to); None when not declared.
pub fn gauge(name: &str, labels: &[(&str, &str)]) -> Option<Counter> {
    series(name, "gauge", labels)
}

pub fn exposition() -> String {
    let mut out = String::new();
    if let Ok(r) = reg().lock() {
        for (name, decl) in &r.decls {
            let _ = writeln!(out, "# HELP {} {}", name, decl.help);
            let _ = writeln!(out, "# TYPE {} {}", name, decl.kind);
            for ((n, labels), v) in &r.series {
                if n != name {
                    continue;
                }
                let l: Vec<String> = labels.iter().map(|(k, v)| format!("{}=\"{}\"", k, v)).collect();
                if l.is_empty() {
                    let _ = writeln!(out, "{} {}", n, v.load(Ordering::Relaxed));
                } else {
                    let _ = writeln!(out, "{}{{{}}} {}", n, l.join(","), v.load(Ordering::Relaxed));
                }
            }
        }
    }
    out
}
