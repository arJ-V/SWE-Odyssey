//! Principals the auth slot produces; KINDS lists every kind (H3c checks bundles against it).
use crate::token::Claims;

#[derive(Debug, Clone)]
pub enum Principal {
    Token(Claims),
    Key { tenant: String, name: String, scopes: Vec<String> },
    Basic { tenant: String, user: String, scopes: Vec<String> },
    Anonymous,
}

impl Principal {
    pub const KINDS: &'static [&'static str] = &["token", "key", "basic"];

    pub fn kind(&self) -> &'static str {
        match self {
            Principal::Token(_) => "token",
            Principal::Key { .. } => "key",
            Principal::Basic { .. } => "basic",
            Principal::Anonymous => "anonymous",
        }
    }
    pub fn tenant(&self) -> Option<&str> {
        match self {
            Principal::Token(c) => Some(&c.ten),
            Principal::Key { tenant, .. } | Principal::Basic { tenant, .. } => Some(tenant),
            Principal::Anonymous => None,
        }
    }
    pub fn scopes(&self) -> &[String] {
        match self {
            Principal::Token(c) => &c.scp,
            Principal::Key { scopes, .. } | Principal::Basic { scopes, .. } => scopes,
            Principal::Anonymous => &[],
        }
    }
    /// `token:<tenant>/<jti>`, `key:<tenant>/<name>`, `basic:<tenant>/<user>`.
    pub fn label(&self) -> String {
        match self {
            Principal::Token(c) => format!("token:{}/{}", c.ten, c.jti),
            Principal::Key { tenant, name, .. } => format!("key:{}/{}", tenant, name),
            Principal::Basic { tenant, user, .. } => format!("basic:{}/{}", tenant, user),
            Principal::Anonymous => "anonymous".to_string(),
        }
    }
    pub fn root(&self) -> String {
        match self {
            Principal::Token(c) => c.par.clone().unwrap_or_else(|| c.jti.clone()),
            _ => self.label(),
        }
    }
    pub fn actor(&self) -> String {
        self.label()
    }
}
