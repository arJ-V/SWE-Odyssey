//! Request extensions: what each slot provides and what the slots after it require
//! (gateway/stack.toml, ADR 0001).
use crate::config::RouteDef;
use std::net::SocketAddr;
use std::sync::Arc;
use std::time::Instant;

/// Provided by the trace slot: the request's correlation id and when it arrived (liveness time).
#[derive(Debug, Clone)]
pub struct TraceCtx {
    pub correlation_id: String,
    pub started: Instant,
}

/// Provided by the trace slot: the peer address of the connection.
#[derive(Debug, Clone, Copy)]
pub struct ClientAddr(pub SocketAddr);

/// Provided by the normalize slot: the path every later slot sees.
#[derive(Debug, Clone)]
pub struct NormalizedPath(pub String);

/// Provided by the normalize slot: the route the request matched. `resource_tenant` is the
/// `{tenant}` segment of the route's prefix (routes with `tenant_from = "path"`), `local` marks
/// the gateway's own routes (router.rs::local_routes).
#[derive(Debug, Clone)]
pub struct RouteMatch {
    pub route: Arc<RouteDef>,
    pub resource_tenant: Option<String>,
    pub local: bool,
}

impl RouteMatch {
    pub fn id(&self) -> &str {
        &self.route.id
    }
    pub fn tier(&self) -> Tier {
        self.route.tier
    }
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

impl AuthKind {
    /// The credential kind a route's `auth` names, from a principal kind.
    pub fn of_kind(kind: &str) -> Option<AuthKind> {
        match kind {
            "token" => Some(AuthKind::Token),
            "key" => Some(AuthKind::Key),
            "basic" => Some(AuthKind::Basic),
            _ => None,
        }
    }
}

/// Provided by the tenant slot only (ADR 0002): the credential's tenant and that tenant's plan.
#[derive(Debug, Clone)]
pub struct TenantCtx {
    pub tenant: String,
    pub plan: String,
}

/// Provided by the limits slot: the limiter instances that admitted the request.
#[derive(Debug, Clone, Default)]
pub struct LimitGrants {
    pub names: Vec<String>,
}
