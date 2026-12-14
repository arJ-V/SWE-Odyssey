//! The repository's registries, read as data. (Some fields are read only to validate the files.)
#![allow(dead_code)]
use serde::Deserialize;
use std::collections::BTreeMap;
use std::path::Path;

pub const ROUTE_ATTRS: &[&str] = &["id", "prefix", "upstream", "tier", "methods", "auth", "tenant_from", "tenant_param", "scope", "encoded_slash"];
pub const TIERS: &[&str] = &["standard", "bulk", "legacy", "admin", "public"];
pub const AUTH_KINDS: &[&str] = &["token", "key", "basic"];
pub const LAYERS: &[&str] = &["platform", "tenant", "route"];

#[derive(Debug, Clone, Deserialize)]
pub struct Route {
    pub id: String,
    pub prefix: String,
    #[serde(default)]
    pub upstream: String,
    #[serde(default)]
    pub tier: String,
    #[serde(default)]
    pub methods: Vec<String>,
    #[serde(default)]
    pub auth: Vec<String>,
    #[serde(default)]
    pub tenant_from: Option<String>,
    #[serde(default)]
    pub tenant_param: Option<String>,
    #[serde(default)]
    pub scope: Option<String>,
    #[serde(default)]
    pub encoded_slash: Option<String>,
}

impl Route {
    pub fn reads(&self) -> bool {
        self.methods.is_empty() || self.methods.iter().any(|m| matches!(m.to_ascii_uppercase().as_str(), "GET" | "HEAD"))
    }
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct RoutesFile {
    #[serde(default)]
    pub basic_fallback: bool,
    #[serde(default)]
    pub route: Vec<Route>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Limiter {
    pub name: String,
    pub kind: String,
    pub key: String,
    #[serde(default)]
    pub tiers: Vec<String>,
    #[serde(default)]
    pub params: Option<toml::Value>,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct LimitsFile {
    #[serde(default)]
    pub limiter: Vec<Limiter>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Slot {
    pub name: String,
    #[serde(default)]
    pub layer: Option<String>,
    #[serde(default)]
    pub handler: Option<String>,
    #[serde(default)]
    pub files: Vec<String>,
    #[serde(default)]
    pub provides: Vec<String>,
    #[serde(default)]
    pub requires: Vec<String>,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct ResponseExts {
    #[serde(default)]
    pub extensions: Vec<String>,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct StackFile {
    #[serde(default)]
    pub slot: Vec<Slot>,
    #[serde(default)]
    pub response: ResponseExts,
}

impl StackFile {
    /// Every extension the stack names (provided, required, or flowing back on responses).
    pub fn extensions(&self) -> Vec<String> {
        let mut all: Vec<String> = self.slot.iter().flat_map(|s| s.provides.iter().chain(s.requires.iter()).cloned()).collect();
        all.extend(self.response.extensions.iter().cloned());
        all.sort();
        all.dedup();
        all
    }
    pub fn slot(&self, name: &str) -> Option<&Slot> {
        self.slot.iter().find(|s| s.name == name)
    }
}

#[derive(Debug, Clone, Deserialize)]
pub struct MetricDecl {
    pub name: String,
    pub kind: String,
    #[serde(default)]
    pub labels: Vec<String>,
    #[serde(default)]
    pub help: String,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct MetricsFile {
    #[serde(default)]
    pub metric: Vec<MetricDecl>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Upstream {
    pub name: String,
    pub authority: String,
    pub connect: String,
    #[serde(default)]
    pub timeout_ms: Option<u64>,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct UpstreamsFile {
    #[serde(default)]
    pub upstream: Vec<Upstream>,
}

pub fn read_text(repo: &Path, rel: &str) -> Result<String, String> {
    std::fs::read_to_string(repo.join(rel)).map_err(|e| format!("{}: {}", rel, e))
}

pub fn read<T: serde::de::DeserializeOwned>(repo: &Path, rel: &str) -> Result<T, String> {
    let text = read_text(repo, rel)?;
    toml::from_str(&text).map_err(|e| format!("{}: {}", rel, e.to_string().replace('\n', " ")))
}

pub fn taxonomy(repo: &Path) -> Result<BTreeMap<String, toml::Table>, String> {
    read(repo, "errors/taxonomy.toml")
}

/// The line (1-based) of the first `key =` at the start of a line, else 1.
pub fn line_of_key(text: &str, key: &str) -> usize {
    text.lines()
        .position(|l| {
            let t = l.trim_start();
            t.strip_prefix(key).map(|r| r.trim_start().starts_with('=')).unwrap_or(false)
        })
        .map(|i| i + 1)
        .unwrap_or(1)
}

/// The line of the n-th (0-based) `[[header]]` table.
pub fn line_of_table(text: &str, header: &str, n: usize) -> usize {
    let want = format!("[[{}]]", header);
    text.lines().enumerate().filter(|(_, l)| l.trim() == want).nth(n).map(|(i, _)| i + 1).unwrap_or(1)
}

/// Bundle files under policies/: (layer, name, version, relative path).
pub fn bundle_files(repo: &Path) -> Vec<(String, String, i64, String)> {
    let mut out = Vec::new();
    for layer in LAYERS {
        let dir = repo.join("policies").join(layer);
        let Ok(rd) = std::fs::read_dir(&dir) else { continue };
        for e in rd.flatten() {
            let file = e.file_name().to_string_lossy().into_owned();
            let Some(stem) = file.strip_suffix(".toml") else { continue };
            let rel = format!("policies/{}/{}", layer, file);
            match stem.rsplit_once(".v").and_then(|(n, v)| v.parse::<i64>().ok().map(|v| (n.to_string(), v))) {
                Some((name, version)) => out.push((layer.to_string(), name, version, rel)),
                None => out.push((layer.to_string(), stem.to_string(), 0, rel)),
            }
        }
    }
    out.sort();
    out
}

pub fn sha256_hex(data: &[u8]) -> String {
    use sha2::{Digest, Sha256};
    Sha256::digest(data).iter().map(|b| format!("{:02x}", b)).collect()
}

/// TOML to JSON, for the database's jsonb columns.
pub fn to_json(v: &toml::Value) -> serde_json::Value {
    match v {
        toml::Value::String(s) => serde_json::Value::String(s.clone()),
        toml::Value::Integer(i) => serde_json::Value::from(*i),
        toml::Value::Float(f) => serde_json::Value::from(*f),
        toml::Value::Boolean(b) => serde_json::Value::Bool(*b),
        toml::Value::Datetime(d) => serde_json::Value::String(d.to_string()),
        toml::Value::Array(a) => serde_json::Value::Array(a.iter().map(to_json).collect()),
        toml::Value::Table(t) => serde_json::Value::Object(t.iter().map(|(k, v)| (k.clone(), to_json(v))).collect()),
    }
}
