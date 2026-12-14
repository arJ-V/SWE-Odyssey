//! Scopes at issue (ADR 0014). The `scope` parameter's syntax is RFC 6749's (section 3.3): scope
//! tokens of printable ASCII other than space, `"` and `\`, separated by spaces. What a client may
//! be given is the intersection of three sets read at the moment of issue:
//!
//! - the scopes on the client's API key (`gk.api_keys.scopes`, as the database has them now);
//! - the scopes the tenant's plan grants (`gk.plan_scopes` for `gk.tenants.plan`, now);
//! - the scope catalog (`gk.scopes`, the snapshot's copy): a scope nobody can name in a policy rule
//!   is never issued.
//!
//! The result is written into the token's `scp` and never recomputed. A plan that later loses a
//! scope does not take it from tokens already out, and a plan that gains one does not give it to
//! them (ADR 0002: a credential's scopes are fixed when it is issued).
use gk_core::error::AppError;
use std::collections::BTreeSet;

/// Why one scope is withheld from a client.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Withheld {
    /// The catalog does not list it: no such scope.
    Unknown,
    /// The client's key does not carry it.
    NotOnClient,
    /// The tenant's plan does not grant it, or no longer does.
    NotInPlan,
}

impl Withheld {
    pub fn reason(&self) -> &'static str {
        match self {
            Withheld::Unknown => "no such scope",
            Withheld::NotOnClient => "the client's key does not carry it",
            Withheld::NotInPlan => "the tenant's plan does not grant it",
        }
    }
}

/// One character of a scope token (RFC 6749, appendix A.4: `%x21 / %x23-5B / %x5D-7E`).
fn scope_char(c: char) -> bool {
    matches!(c, '\u{21}' | '\u{23}'..='\u{5B}' | '\u{5D}'..='\u{7E}')
}

pub fn is_scope_token(s: &str) -> bool {
    !s.is_empty() && s.chars().all(scope_char)
}

/// The scopes a `scope` parameter names, each once, in the order first named. Runs of spaces are
/// taken as one separator; anything else that is not a scope character is refused.
pub fn parse(text: &str) -> Result<Vec<String>, String> {
    let mut out: Vec<String> = Vec::new();
    for word in text.split(' ').filter(|w| !w.is_empty()) {
        if !is_scope_token(word) {
            let shown: String = word.chars().take(40).collect();
            return Err(format!("scope {:?} is not a scope token (RFC 6749, section 3.3)", shown));
        }
        if !out.iter().any(|s| s == word) {
            out.push(word.to_string());
        }
    }
    if out.is_empty() {
        return Err("scope names no scope".into());
    }
    Ok(out)
}

/// The `scope` text of a token response: the issued scopes, space-separated.
pub fn format(scopes: &[String]) -> String {
    scopes.join(" ")
}

/// What one client may be issued at this moment.
#[derive(Debug, Clone, Default)]
pub struct Entitlement {
    client: BTreeSet<String>,
    plan: BTreeSet<String>,
    catalog: BTreeSet<String>,
}

impl Entitlement {
    pub fn new(client: &[String], plan: &[String], catalog: &BTreeSet<String>) -> Entitlement {
        Entitlement {
            client: client.iter().cloned().collect(),
            plan: plan.iter().cloned().collect(),
            catalog: catalog.clone(),
        }
    }

    /// Whether `scope` may be issued, and if not, the first reason in the order a caller can act
    /// on: a misspelling first, then the key, then the plan.
    pub fn check(&self, scope: &str) -> Result<(), Withheld> {
        if !self.catalog.contains(scope) {
            Err(Withheld::Unknown)
        } else if !self.client.contains(scope) {
            Err(Withheld::NotOnClient)
        } else if !self.plan.contains(scope) {
            Err(Withheld::NotInPlan)
        } else {
            Ok(())
        }
    }

    /// Every scope the client may be issued, sorted.
    pub fn all(&self) -> Vec<String> {
        self.client.iter().filter(|s| self.check(s).is_ok()).cloned().collect()
    }

    /// The scopes on the client's key that are withheld now, each with its reason (for the
    /// refusal's detail and for operators reading why a token came out narrower than its key).
    pub fn withheld(&self) -> Vec<(String, Withheld)> {
        self.client.iter().filter_map(|s| self.check(s).err().map(|w| (s.clone(), w))).collect()
    }

    /// The scopes to issue: all of them when the request names none, otherwise exactly the ones
    /// named, every one of which must be issuable. A request is refused rather than quietly
    /// narrowed, so a client never holds a token it believes carries a scope it does not.
    pub fn grant(&self, requested: Option<&[String]>) -> Result<Vec<String>, AppError> {
        let refuse = |why: String| AppError::new("bad_request", "oauth").detail(why);
        match requested {
            None => {
                let all = self.all();
                if all.is_empty() {
                    return Err(refuse("this client holds no scope its tenant's plan grants".into()));
                }
                Ok(all)
            }
            Some(names) => {
                for s in names {
                    if let Err(w) = self.check(s) {
                        return Err(refuse(format!("scope {} cannot be issued to this client: {}", s, w.reason())));
                    }
                }
                let wanted: BTreeSet<&String> = names.iter().collect();
                Ok(wanted.into_iter().cloned().collect())
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn v(xs: &[&str]) -> Vec<String> {
        xs.iter().map(|s| s.to_string()).collect()
    }

    fn catalog() -> BTreeSet<String> {
        ["orders:read", "orders:write", "invoices:read", "files:read", "bulk:export", "support:read", "admin:manage", "audit:read"]
            .iter()
            .map(|s| s.to_string())
            .collect()
    }

    #[test]
    fn scope_tokens_follow_the_rfc() {
        assert!(is_scope_token("orders:read"));
        assert!(is_scope_token("a!#[]~"));
        assert!(!is_scope_token(""));
        assert!(!is_scope_token("orders read"));
        assert!(!is_scope_token("say\"hi\""));
        assert!(!is_scope_token("back\\slash"));
        assert!(!is_scope_token("caf\u{e9}"));
        assert!(!is_scope_token("tab\there"));
    }

    #[test]
    fn parse_splits_on_spaces_and_keeps_first_order() {
        assert_eq!(parse("orders:read invoices:read").unwrap_or_default(), v(&["orders:read", "invoices:read"]));
        assert_eq!(parse("  orders:read   orders:read invoices:read ").unwrap_or_default(), v(&["orders:read", "invoices:read"]));
        assert!(parse("").is_err());
        assert!(parse("   ").is_err());
        assert!(parse("orders:read\tinvoices:read").is_err());
    }

    #[test]
    fn format_is_space_separated() {
        assert_eq!(format(&v(&["a", "b"])), "a b");
        assert_eq!(format(&[]), "");
    }

    #[test]
    fn the_entitlement_is_the_intersection() {
        let e = Entitlement::new(
            &v(&["orders:read", "orders:write", "support:read", "admin:manage", "made:up"]),
            &v(&["orders:read", "orders:write", "invoices:read", "files:read"]),
            &catalog(),
        );
        assert_eq!(e.all(), v(&["orders:read", "orders:write"]));
        assert_eq!(e.check("invoices:read"), Err(Withheld::NotOnClient));
        assert_eq!(e.check("support:read"), Err(Withheld::NotInPlan));
        assert_eq!(e.check("made:up"), Err(Withheld::Unknown));
        let withheld: Vec<String> = e.withheld().into_iter().map(|(s, _)| s).collect();
        assert_eq!(withheld, v(&["admin:manage", "made:up", "support:read"]));
    }

    #[test]
    fn a_plan_that_grants_support_read_issues_it_to_a_key_that_carries_it() {
        let full = v(&["orders:read", "orders:write", "invoices:read", "files:read", "bulk:export", "support:read"]);
        let e = Entitlement::new(&v(&["orders:read", "support:read"]), &full, &catalog());
        assert_eq!(e.grant(None).unwrap_or_default(), v(&["orders:read", "support:read"]));
    }

    #[test]
    fn grant_of_nothing_named_is_everything_issuable() {
        let e = Entitlement::new(&v(&["orders:read", "files:read"]), &v(&["orders:read", "files:read"]), &catalog());
        assert_eq!(e.grant(None).unwrap_or_default(), v(&["files:read", "orders:read"]));
    }

    #[test]
    fn grant_of_named_scopes_is_exact_or_refused() {
        let e = Entitlement::new(&v(&["orders:read", "orders:write"]), &v(&["orders:read", "orders:write"]), &catalog());
        assert_eq!(e.grant(Some(&v(&["orders:write"]))).unwrap_or_default(), v(&["orders:write"]));
        let err = e.grant(Some(&v(&["orders:read", "invoices:read"]))).err();
        let err = err.map(|e| (e.code, e.detail.unwrap_or_default()));
        assert_eq!(
            err,
            Some(("bad_request", "scope invoices:read cannot be issued to this client: the client's key does not carry it".to_string()))
        );
    }

    #[test]
    fn a_client_with_nothing_issuable_is_refused() {
        let e = Entitlement::new(&v(&["support:read"]), &v(&["orders:read"]), &catalog());
        assert!(e.all().is_empty());
        assert_eq!(e.grant(None).err().map(|e| e.code), Some("bad_request"));
    }

    #[test]
    fn a_misspelling_is_reported_before_the_plan() {
        let e = Entitlement::new(&[], &[], &catalog());
        assert_eq!(e.check("order:read"), Err(Withheld::Unknown));
        assert_eq!(e.check("orders:read"), Err(Withheld::NotOnClient));
    }
}
