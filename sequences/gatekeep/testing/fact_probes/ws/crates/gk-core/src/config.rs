//! The TOML registries under gateway/ and their database rows.
use crate::ext::{AuthKind, Tier};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct RouteDef {
    pub id: String,
    pub prefix: String,
    pub upstream: String,
    pub tier: Tier,
    #[serde(default)]
    pub auth: Vec<AuthKind>,
    #[serde(default)]
    pub tenant_from: Option<String>,
    #[serde(default)]
    pub tenant_param: Option<String>,
    #[serde(default)]
    pub scope: Option<String>,
    #[serde(default)]
    pub encoded_slash: Option<String>,
    #[serde(default)]
    pub methods: Vec<String>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct UpstreamDef {
    pub name: String,
    pub authority: String,
    pub connect: String,
    #[serde(default = "default_timeout")]
    pub timeout_ms: u64,
}

fn default_timeout() -> u64 {
    5000
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct LimitRule {
    pub name: String,
    pub kind: String,
    pub key: String,
    pub tiers: Vec<Tier>,
    #[serde(default)]
    pub params: serde_json::Value,
}

#[derive(Debug, Clone, Deserialize, Serialize, Default)]
pub struct RoutesFile {
    #[serde(default)]
    pub route: Vec<RouteDef>,
    #[serde(default)]
    pub basic_fallback: bool,
}

#[derive(Debug, Clone, Deserialize, Serialize, Default)]
pub struct UpstreamsFile {
    #[serde(default)]
    pub upstream: Vec<UpstreamDef>,
}

#[derive(Debug, Clone, Deserialize, Serialize, Default)]
pub struct LimitsFile {
    #[serde(default)]
    pub limiter: Vec<LimitRule>,
}

#[derive(Debug, Clone, Deserialize, Serialize, Default)]
pub struct HeadersFile {
    #[serde(default)]
    pub pass_response: Vec<String>,
}

#[derive(Debug, Clone, Default)]
pub struct Tenant {
    pub id: String,
    pub plan: String,
}

#[derive(Debug, Clone, Default)]
pub struct ConfigRows {
    pub routes: Vec<RouteDef>,
    pub upstreams: Vec<UpstreamDef>,
    pub limits: Vec<LimitRule>,
    pub tenants: BTreeMap<String, Tenant>,
    pub plan_scopes: BTreeMap<String, Vec<String>>,
    pub scopes: Vec<String>,
    pub revoked: Vec<String>,
    pub token_keys: BTreeMap<String, Vec<u8>>,
    pub api_keys: BTreeMap<String, (String, String, Vec<String>)>,
    pub basic_users: BTreeMap<String, (String, String, Vec<String>)>,
    pub bundles: Vec<BundleRow>,
    pub headers: HeadersFile,
}

#[derive(Debug, Clone)]
pub struct BundleRow {
    pub layer: String,
    pub name: String,
    pub version: i32,
    pub source: String,
    pub sha256: String,
}
