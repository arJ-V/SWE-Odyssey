//! Request extensions the slots provide and require (H1).
use std::net::SocketAddr;
use std::sync::Arc;

#[derive(Debug, Clone)]
pub struct TraceCtx {
    pub correlation_id: String,
    pub started: std::time::Instant,
}

#[derive(Debug, Clone, Copy)]
pub struct ClientAddr(pub SocketAddr);

#[derive(Debug, Clone)]
pub struct NormalizedPath(pub String);

#[derive(Debug, Clone)]
pub struct RouteMatch {
    pub route_id: Arc<str>,
    pub upstream: Arc<str>,
    pub tier: Tier,
    pub auth: Vec<AuthKind>,
    pub resource_tenant: Option<String>,
    pub tenant_param: Option<String>,
    pub scope: Option<String>,
    pub encoded_slash_pass: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, serde::Deserialize, serde::Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Tier {
    Standard,
    Bulk,
    Legacy,
    Admin,
    Public,
}

impl Tier {
    pub fn as_str(&self) -> &'static str {
        match self {
            Tier::Standard => "standard",
            Tier::Bulk => "bulk",
            Tier::Legacy => "legacy",
            Tier::Admin => "admin",
            Tier::Public => "public",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, serde::Deserialize, serde::Serialize)]
#[serde(rename_all = "lowercase")]
pub enum AuthKind {
    Token,
    Key,
    Basic,
}

#[derive(Debug, Clone)]
pub struct TenantCtx {
    pub tenant: String,
    pub plan: String,
}

#[derive(Debug, Clone, Default)]
pub struct LimitGrants {
    pub names: Vec<String>,
}
