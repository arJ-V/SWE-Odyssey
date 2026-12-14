//! Principals (ADR 0002). The auth slot makes one per authenticated request; `KINDS` lists every
//! kind a credential can produce, and the gateway's policy compiler refuses a rule that names any
//! other kind (ADR 0003).
use crate::token::Claims;

#[derive(Debug, Clone)]
pub enum Principal {
    /// A root token (`gk1.`), or a child minted by the legacy child endpoint (it carries `par`).
    Token(Claims),
    /// An API key (`gkk_`), by its tenant and name.
    Key { tenant: String, name: String, scopes: Vec<String> },
    /// A legacy Basic login (report bots on the legacy routes).
    Basic { tenant: String, login: String, scopes: Vec<String> },
}

impl Principal {
    pub const KINDS: &'static [&'static str] = &["token", "key", "basic"];

    pub fn kind(&self) -> &'static str {
        match self {
            Principal::Token(_) => "token",
            Principal::Key { .. } => "key",
            Principal::Basic { .. } => "basic",
        }
    }

    /// The tenant the credential belongs to; a credential fixes its tenant.
    pub fn tenant(&self) -> &str {
        match self {
            Principal::Token(c) => &c.ten,
            Principal::Key { tenant, .. } | Principal::Basic { tenant, .. } => tenant,
        }
    }

    /// The scopes the credential was issued with.
    pub fn scopes(&self) -> &[String] {
        match self {
            Principal::Token(c) => &c.scp,
            Principal::Key { scopes, .. } | Principal::Basic { scopes, .. } => scopes,
        }
    }

    pub fn has_scope(&self, scope: &str) -> bool {
        self.scopes().iter().any(|s| s == scope)
    }

    /// What policy principal patterns match after the kind: `<tenant>/<jti>`, `<tenant>/<key
    /// name>`, `<tenant>/<login>` (`token:t-acme/*`, `key:t-platform/sync`).
    pub fn label(&self) -> String {
        match self {
            Principal::Token(c) => format!("{}/{}", c.ten, c.jti),
            Principal::Key { tenant, name, .. } => format!("{}/{}", tenant, name),
            Principal::Basic { tenant, login, .. } => format!("{}/{}", tenant, login),
        }
    }

    /// The credential's identity: `token:<jti>`, `key:<tenant>/<name>`, `basic:<login>`. The
    /// proxy sends it upstream as `X-GK-Principal`; the `principal` limit key is this value.
    pub fn id(&self) -> String {
        match self {
            Principal::Token(c) => format!("token:{}", c.jti),
            Principal::Key { tenant, name, .. } => format!("key:{}/{}", tenant, name),
            Principal::Basic { login, .. } => format!("basic:{}", login),
        }
    }

    /// The credential a token was derived from: a legacy child's `par`, otherwise the credential
    /// itself.
    pub fn root(&self) -> String {
        match self {
            Principal::Token(c) => format!("token:{}", c.par.as_deref().unwrap_or(&c.jti)),
            _ => self.id(),
        }
    }
}
