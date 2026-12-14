//! The authenticators (ADR 0002): for each kind of credential, how it is presented, which presented
//! values are its, and how it becomes a principal. The auth slot runs the first entry of
//! `AUTHENTICATORS` that takes the presented credential; `Principal::KINDS` lists exactly the kinds
//! these entries produce (`gatectl verify`, H3-kinds), so a policy rule can name only a kind some
//! credential really produces.
use crate::{apikey, basic, token, Principal};
use gk_core::error::AppError;
use gk_core::snapshot::Snapshot;

/// How a credential is presented in the `Authorization` header.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Scheme {
    Bearer,
    Basic,
}

pub struct Authenticator {
    /// The principal kind it produces (`token`, `key`, ...), as policy rules name it.
    pub kind: &'static str,
    pub scheme: Scheme,
    /// Whether a value presented under `scheme` is this authenticator's to check.
    pub takes: fn(&str) -> bool,
    pub authenticate: fn(&Snapshot, &str) -> Result<Principal, AppError>,
}

/// In the order the auth slot tries them.
pub static AUTHENTICATORS: &[Authenticator] = &[
    Authenticator { kind: "key", scheme: Scheme::Bearer, takes: apikey::takes, authenticate: apikey::authenticate },
    Authenticator { kind: "token", scheme: Scheme::Bearer, takes: token::takes, authenticate: token::authenticate },
    Authenticator { kind: "basic", scheme: Scheme::Basic, takes: basic::takes, authenticate: basic::authenticate },
];

/// The authenticator for a presented credential, if any takes it.
pub fn find(scheme: Scheme, value: &str) -> Option<&'static Authenticator> {
    AUTHENTICATORS.iter().find(|a| a.scheme == scheme && (a.takes)(value))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_produced_kind_is_listed() {
        for a in AUTHENTICATORS {
            assert!(Principal::KINDS.contains(&a.kind), "{} is not in Principal::KINDS", a.kind);
        }
        for k in Principal::KINDS {
            assert!(AUTHENTICATORS.iter().any(|a| a.kind == *k), "no authenticator produces {}", k);
        }
    }

    #[test]
    fn keys_before_tokens() {
        assert_eq!(find(Scheme::Bearer, "gkk_0123").map(|a| a.kind), Some("key"));
        assert_eq!(find(Scheme::Bearer, "gk1.e30.sig").map(|a| a.kind), Some("token"));
        assert_eq!(find(Scheme::Basic, "Ym90OnB3").map(|a| a.kind), Some("basic"));
    }
}
