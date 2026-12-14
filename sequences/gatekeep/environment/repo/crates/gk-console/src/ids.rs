//! The forms of the identifiers the console accepts, checked before any query uses them, so that a
//! typo is refused with `invalid_id` and the field it was in rather than "not found".
//!
//! | What | Form | Example |
//! |---|---|---|
//! | tenant id | `t-` then lower-case letters, digits and `-` | `t-birch` |
//! | plan | lower-case letters, digits, `-` and `_` | `enterprise` |
//! | scope | `<resource>:<verb>`, lower-case words with `_` | `orders:read` |
//! | API key name | lower-case letters, digits and `-` | `warehouse-sync` |
//! | token id (jti) | letters, digits, `-` and `_` | `t-5f0c...` |
//! | bundle | `<layer>/<name>` with a layer of `platform`, `tenant`, `route` | `route/orders` |
//! | operator | `<team>:<who>` | `am:jordan` |
use crate::error::ConsoleError;

pub const LAYERS: [&str; 3] = ["platform", "tenant", "route"];

fn word(s: &str, extra: &[char]) -> bool {
    !s.is_empty() && s.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || extra.contains(&c))
}

fn invalid(field: &str, value: &str, form: &str) -> ConsoleError {
    let shown: String = value.chars().take(80).collect();
    ConsoleError::new("invalid_id").detail(format!("{}: {:?} is not {}", field, shown, form))
}

pub fn tenant(id: &str) -> Result<&str, ConsoleError> {
    match id.strip_prefix("t-") {
        Some(rest) if id.len() <= 64 && word(rest, &['-']) && !rest.starts_with('-') && !rest.ends_with('-') => Ok(id),
        _ => Err(invalid("tenant", id, "a tenant id (t-<name>)")),
    }
}

pub fn plan(name: &str) -> Result<&str, ConsoleError> {
    if name.len() <= 40 && word(name, &['-', '_']) {
        Ok(name)
    } else {
        Err(invalid("plan", name, "a plan name (lower-case letters, digits, - and _)"))
    }
}

pub fn scope(s: &str) -> Result<&str, ConsoleError> {
    match s.split_once(':') {
        Some((res, verb)) if s.len() <= 64 && word(res, &['_', '-']) && word(verb, &['_']) => Ok(s),
        _ => Err(invalid("scope", s, "a scope (<resource>:<verb>)")),
    }
}

pub fn key_name(name: &str) -> Result<&str, ConsoleError> {
    if name.len() <= 48 && word(name, &['-']) && !name.starts_with('-') {
        Ok(name)
    } else {
        Err(invalid("name", name, "an API key name (lower-case letters, digits and -)"))
    }
}

pub fn jti(id: &str) -> Result<&str, ConsoleError> {
    if !id.is_empty() && id.len() <= 64 && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_') {
        Ok(id)
    } else {
        Err(invalid("jti", id, "a token id"))
    }
}

pub fn layer(l: &str) -> Result<&str, ConsoleError> {
    if LAYERS.contains(&l) {
        Ok(l)
    } else {
        Err(invalid("layer", l, "one of platform, tenant, route"))
    }
}

pub fn bundle_name(n: &str) -> Result<&str, ConsoleError> {
    if n.len() <= 64 && word(n, &['-', '_']) {
        Ok(n)
    } else {
        Err(invalid("bundle", n, "a bundle name"))
    }
}

/// `<team>:<who>`: the name a console write is recorded under (`updated_by`, the audit entry).
pub fn operator(name: &str) -> Result<&str, ConsoleError> {
    match name.split_once(':') {
        Some((team, who)) if name.len() <= 64 && word(team, &['-']) && word(who, &['-', '.', '_']) => Ok(name),
        _ => Err(invalid("operator", name, "<team>:<who>")),
    }
}

/// A credential named in a URL: `token:<jti>`, `key:<tenant>/<name>`, or a bare jti.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum CredentialRef {
    Token(String),
    Key { tenant: String, name: String },
}

impl CredentialRef {
    pub fn parse(text: &str) -> Result<CredentialRef, ConsoleError> {
        if let Some(rest) = text.strip_prefix("key:") {
            let Some((t, n)) = rest.split_once('/') else {
                return Err(invalid("credential", text, "key:<tenant>/<name>"));
            };
            return Ok(CredentialRef::Key { tenant: tenant(t)?.to_string(), name: key_name(n)?.to_string() });
        }
        let id = text.strip_prefix("token:").unwrap_or(text);
        Ok(CredentialRef::Token(jti(id)?.to_string()))
    }

    pub fn label(&self) -> String {
        match self {
            CredentialRef::Token(j) => format!("token:{}", j),
            CredentialRef::Key { tenant, name } => format!("key:{}/{}", tenant, name),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tenants() {
        assert!(tenant("t-birch").is_ok());
        assert!(tenant("t-dev-lab2").is_ok());
        for bad in ["birch", "t-", "t-Birch", "t--x", "t-x-", "t-x y", "t-x/../y", "T-x"] {
            assert!(tenant(bad).is_err(), "{}", bad);
        }
        let e = tenant("acme").unwrap_err();
        assert_eq!(e.code, "invalid_id");
        assert!(e.detail.contains("tenant"));
    }

    #[test]
    fn scopes_and_plans() {
        assert!(scope("orders:read").is_ok());
        assert!(scope("bulk:export").is_ok());
        assert!(scope("files_v2:read_all").is_ok());
        for bad in ["orders", "orders:", ":read", "Orders:read", "orders:read:all", "orders:re ad"] {
            assert!(scope(bad).is_err(), "{}", bad);
        }
        assert!(plan("enterprise").is_ok());
        assert!(plan("growth_2025").is_ok());
        assert!(plan("Enterprise").is_err());
        assert!(plan("").is_err());
    }

    #[test]
    fn operators() {
        assert!(operator("am:jordan").is_ok());
        assert!(operator("support:r.kim").is_ok());
        assert!(operator("platform-oncall:pat_l").is_ok());
        for bad in ["jordan", "am:", ":jordan", "AM:jordan", "am:jo rdan"] {
            assert!(operator(bad).is_err(), "{}", bad);
        }
    }

    #[test]
    fn credential_refs() {
        assert_eq!(CredentialRef::parse("token:t-0a1b").unwrap(), CredentialRef::Token("t-0a1b".into()));
        assert_eq!(CredentialRef::parse("c-77ff").unwrap(), CredentialRef::Token("c-77ff".into()));
        assert_eq!(
            CredentialRef::parse("key:t-birch/warehouse-sync").unwrap(),
            CredentialRef::Key { tenant: "t-birch".into(), name: "warehouse-sync".into() }
        );
        assert_eq!(CredentialRef::parse("key:t-birch/warehouse-sync").unwrap().label(), "key:t-birch/warehouse-sync");
        assert!(CredentialRef::parse("key:t-birch").is_err());
        assert!(CredentialRef::parse("token:a/b").is_err());
        assert!(CredentialRef::parse("").is_err());
    }

    #[test]
    fn bundles() {
        assert!(layer("route").is_ok());
        assert!(layer("global").is_err());
        assert!(bundle_name("tenant-isolation").is_ok());
        assert!(bundle_name("../x").is_err());
    }
}
