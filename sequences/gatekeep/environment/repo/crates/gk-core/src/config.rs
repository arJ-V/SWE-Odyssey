//! The registries under gateway/ and errors/, as `gatectl deploy --component config` stores them,
//! and the rows a snapshot is built from.
use crate::error::Taxonomy;
use crate::ext::{AuthKind, Tier};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

/// One `[[route]]` of gateway/routes.toml (attributes: ADR 0001, `gatectl audit-routes`).
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct RouteDef {
    pub id: String,
    pub prefix: String,
    pub upstream: String,
    pub tier: Tier,
    #[serde(default)]
    pub methods: Vec<String>,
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
}

impl RouteDef {
    pub fn allows_method(&self, method: &str) -> bool {
        self.methods.is_empty() || self.methods.iter().any(|m| m.eq_ignore_ascii_case(method))
    }
}

/// File-level settings of gateway/routes.toml.
#[derive(Debug, Clone, Default, Deserialize, Serialize)]
pub struct RouteSettings {
    #[serde(default)]
    pub basic_fallback: bool,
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
    2000
}

/// One `[[limiter]]` of gateway/limits.toml; `params` is stored as jsonb and validated only by the
/// limiter kind's own `build` (gk-limits).
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct LimitRule {
    pub name: String,
    pub kind: String,
    pub key: String,
    pub tiers: Vec<Tier>,
    #[serde(default)]
    pub params: serde_json::Value,
}

/// gateway/headers.toml: the response headers an upstream may pass back (ADR 0008).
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

#[derive(Debug, Clone)]
pub struct ApiKeyRow {
    pub tenant: String,
    pub name: String,
    pub scopes: Vec<String>,
}

#[derive(Debug, Clone)]
pub struct BasicUserRow {
    pub tenant: String,
    pub salt: String,
    pub password_hash: String,
    pub scopes: Vec<String>,
}

/// One row of gk.policy_bundles. Every deployed version is loaded; `active` marks the one the
/// database says is in force.
#[derive(Debug, Clone)]
pub struct BundleRow {
    pub layer: String,
    pub name: String,
    pub version: i32,
    pub source: String,
    pub sha256: String,
    pub active: bool,
}

#[derive(Debug, Clone, Default)]
pub struct ConfigRows {
    pub routes: Vec<RouteDef>,
    pub route_settings: RouteSettings,
    pub upstreams: Vec<UpstreamDef>,
    pub limits: Vec<LimitRule>,
    pub tenants: BTreeMap<String, Tenant>,
    pub scopes: BTreeSet<String>,
    pub revoked: BTreeSet<String>,
    /// Each tenant's active key: it signs new root tokens (ADR 0002).
    pub token_keys: BTreeMap<String, Vec<u8>>,
    /// Each tenant's keys that verify its root tokens: the active key and every rotated-out key
    /// not yet retired (ADR 0002, "Keys").
    pub verify_keys: BTreeMap<String, Vec<Vec<u8>>>,
    pub api_keys: BTreeMap<String, ApiKeyRow>,
    pub basic_users: BTreeMap<String, BasicUserRow>,
    pub bundles: Vec<BundleRow>,
    pub headers: HeadersFile,
    pub metrics: Vec<crate::metrics::MetricDecl>,
    pub taxonomy: Taxonomy,
}
