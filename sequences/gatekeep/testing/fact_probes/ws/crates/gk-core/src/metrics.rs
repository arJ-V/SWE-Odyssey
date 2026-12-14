//! Metrics declared in gateway/metrics.toml, created only here (C5).
use serde::Deserialize;
use std::collections::BTreeMap;
use std::fmt::Write;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, OnceLock};

#[derive(Debug, Deserialize, Clone)]
pub struct MetricDecl {
    pub name: String,
    pub kind: String,
    #[serde(default)]
    pub labels: Vec<String>,
    #[serde(default)]
    pub help: String,
}

#[derive(Debug, Deserialize, Default)]
pub struct MetricsFile {
    #[serde(default)]
    pub metric: Vec<MetricDecl>,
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

pub fn declare_from(text: &str) -> Result<usize, String> {
    let f: MetricsFile = toml::from_str(text).map_err(|e| e.to_string())?;
    let mut r = reg().lock().map_err(|_| "poisoned")?;
    for d in f.metric {
        r.decls.insert(d.name.clone(), d);
    }
    Ok(r.decls.len())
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
    pub fn get(&self) -> u64 {
        self.0.load(Ordering::Relaxed)
    }
}

pub fn counter(name: &str, labels: &[(&str, &str)]) -> Option<Counter> {
    let mut r = reg().lock().ok()?;
    let decl = r.decls.get(name)?.clone();
    if decl.labels.len() != labels.len() || labels.iter().any(|(k, _)| !decl.labels.iter().any(|l| l == k)) {
        return None;
    }
    let key = (name.to_string(), labels.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect::<Vec<_>>());
    Some(Counter(r.series.entry(key).or_insert_with(|| Arc::new(AtomicU64::new(0))).clone()))
}

pub fn render() -> String {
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
                let _ = writeln!(out, "{}{{{}}} {}", n, l.join(","), v.load(Ordering::Relaxed));
            }
        }
    }
    out
}
