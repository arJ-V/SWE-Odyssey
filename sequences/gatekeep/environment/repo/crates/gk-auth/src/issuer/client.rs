//! The client of the token endpoint (ADR 0014): an API key. The auth slot authenticates it like on
//! any route that takes keys (`gkk_...` as the bearer credential); the issuer then reads the key's
//! row again in the issuing transaction, so a key revoked a moment ago issues nothing even while
//! the snapshot still holds it.
//!
//! No other credential is a client. A root token asking for a root token would turn every token
//! into one that renews itself for ever, past its own expiry and past its scopes' history; a child
//! is a narrowing of its root and never becomes a root; a legacy Basic login (accepted on every
//! route while `basic_fallback` is on) must not become a bearer token.
use crate::Principal;
use gk_core::error::AppError;

/// What every issued token's `sub` starts with: `client:<key name>`. The tenant is the token's
/// own (`ten`), so the key is named in full by the two.
pub const SUBJECT_PREFIX: &str = "client:";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Client {
    pub tenant: String,
    pub name: String,
    /// The key's scopes: as the snapshot had them when the auth slot ran, until `confirmed`
    /// replaces them with the database's.
    pub scopes: Vec<String>,
}

impl Client {
    /// The client a request's principal is, if it may be one.
    pub fn of(principal: &Principal) -> Result<Client, AppError> {
        match principal {
            Principal::Key { tenant, name, scopes } => Ok(Client { tenant: tenant.clone(), name: name.clone(), scopes: scopes.clone() }),
            other => Err(AppError::new("credential_not_accepted", "oauth")
                .detail(format!("a {} credential cannot obtain a token; a client is an API key", other.kind()))),
        }
    }

    /// `<tenant>/<name>`: what `client_id` names, and the policy label of the key (ADR 0002).
    pub fn id(&self) -> String {
        format!("{}/{}", self.tenant, self.name)
    }

    /// The `sub` of the tokens it is issued.
    pub fn subject(&self) -> String {
        format!("{}{}", SUBJECT_PREFIX, self.name)
    }

    /// The client as the database has it at the moment of issue: `row` is the key's current
    /// scopes, or `None` when the key is revoked or gone.
    pub fn confirmed(self, row: Option<Vec<String>>) -> Result<Client, AppError> {
        match row {
            Some(scopes) => Ok(Client { scopes, ..self }),
            None => Err(AppError::new("key_invalid", "oauth").detail(format!("key {} is revoked", self.id()))),
        }
    }
}

/// The key name in an issued token's `sub`, if the token came from this issuer.
pub fn issued_to(sub: &str) -> Option<&str> {
    sub.strip_prefix(SUBJECT_PREFIX).filter(|n| !n.is_empty())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::token::Claims;

    fn key() -> Principal {
        Principal::Key { tenant: "t-devco".into(), name: "erp".into(), scopes: vec!["orders:read".into()] }
    }

    #[test]
    fn an_api_key_is_a_client() {
        let c = Client::of(&key());
        assert_eq!(c.as_ref().map(|c| c.id()).ok(), Some("t-devco/erp".to_string()));
        assert_eq!(c.as_ref().map(|c| c.subject()).ok(), Some("client:erp".to_string()));
        assert_eq!(c.map(|c| c.scopes).unwrap_or_default(), vec!["orders:read".to_string()]);
    }

    #[test]
    fn a_token_is_not_a_client() {
        let token = Principal::Token(Claims {
            jti: "t-1".into(),
            ten: "t-devco".into(),
            sub: "integration".into(),
            scp: vec!["orders:read".into()],
            exp: i64::MAX,
            pfx: None,
            par: None,
        });
        let err = Client::of(&token).err();
        assert_eq!(err.as_ref().map(|e| e.code), Some("credential_not_accepted"));
        assert!(err.and_then(|e| e.detail).unwrap_or_default().contains("a token credential"));
    }

    #[test]
    fn the_database_has_the_last_word() {
        let c = Client::of(&key()).expect("a key is a client");
        let now = c.clone().confirmed(Some(vec!["orders:read".into(), "invoices:read".into()]));
        assert_eq!(now.map(|c| c.scopes.len()).ok(), Some(2));
        assert_eq!(c.confirmed(None).err().map(|e| e.code), Some("key_invalid"));
    }

    #[test]
    fn issued_subjects_name_the_key() {
        assert_eq!(issued_to("client:erp"), Some("erp"));
        assert_eq!(issued_to("client:"), None);
        assert_eq!(issued_to("integration"), None);
        assert_eq!(issued_to("console:ana.adler"), None);
    }
}
