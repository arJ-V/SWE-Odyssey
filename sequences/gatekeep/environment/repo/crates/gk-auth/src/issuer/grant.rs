//! The token request (RFC 6749 section 4.4.2; ADR 0014): what a client asks for.
//!
//! | Parameter | |
//! |---|---|
//! | `grant_type` | required, `client_credentials` (the only grant this issuer has) |
//! | `scope` | optional; the scopes wanted, space-separated; absent: every scope the client may be issued |
//! | `expires_in` | optional, whole seconds, from `min_s` to `max_s`; absent: `default_s` (not in RFC 6749's request, which leaves the lifetime to the server) |
//! | `client_id` | optional; when sent it must name the presented key (`<tenant>/<name>`) |
//!
//! The client authenticates with its API key as the bearer credential (the auth slot does that), so
//! `client_secret` in the body is refused: a key sent in a body is a key in someone's request log.
use super::client::Client;
use super::params::Params;
use super::scopes;
use gk_core::error::AppError;

pub const GRANT_TYPE: &str = "client_credentials";

/// The lifetimes the issuer gives, in seconds of business time (ADR 0007).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Lifetimes {
    pub default_s: i64,
    pub min_s: i64,
    pub max_s: i64,
}

/// One hour, and never longer: a client asks again rather than holding a long-lived token, and an
/// issued token outlives its key's rotation by an hour at most (runbook key-rotation.md).
pub const LIFETIMES: Lifetimes = Lifetimes { default_s: 3600, min_s: 300, max_s: 3600 };

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Grant {
    /// The scopes named, or `None` for every scope the client may be issued.
    pub scopes: Option<Vec<String>>,
    pub lifetime_s: i64,
    /// The `client_id` sent, if any.
    pub client_id: Option<String>,
}

fn refuse(why: impl Into<String>) -> AppError {
    AppError::new("bad_request", "oauth").detail(why)
}

impl Grant {
    pub fn from_params(p: &Params, lifetimes: &Lifetimes) -> Result<Grant, AppError> {
        match p.get("grant_type") {
            None => return Err(refuse("grant_type is required (client_credentials)")),
            Some(GRANT_TYPE) => {}
            Some(other) => {
                let shown: String = other.chars().take(40).collect();
                return Err(refuse(format!("grant_type {:?} is not supported; this endpoint issues client_credentials only", shown)));
            }
        }
        if p.get("client_secret").is_some() {
            return Err(refuse("send the API key as the bearer credential, never in the body (client_secret)"));
        }
        let scopes = p.get("scope").map(scopes::parse).transpose().map_err(refuse)?;
        let lifetime_s = match p.get("expires_in") {
            None => lifetimes.default_s,
            Some(text) => {
                let secs = if text.bytes().all(|b| b.is_ascii_digit()) && text.len() <= 9 { text.parse::<i64>().ok() } else { None };
                match secs {
                    Some(s) if (lifetimes.min_s..=lifetimes.max_s).contains(&s) => s,
                    _ => {
                        return Err(refuse(format!(
                            "expires_in must be whole seconds from {} to {}",
                            lifetimes.min_s, lifetimes.max_s
                        )))
                    }
                }
            }
        };
        Ok(Grant { scopes, lifetime_s, client_id: p.get("client_id").map(str::to_string) })
    }

    /// A `client_id`, when sent, names the presented key; a request that names another client is
    /// refused rather than served for the key that happened to authenticate it.
    pub fn check_client(&self, client: &Client) -> Result<(), AppError> {
        match &self.client_id {
            Some(id) if *id != client.id() => Err(refuse("client_id does not name the presented API key")),
            _ => Ok(()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn grant(body: &str) -> Result<Grant, AppError> {
        let p = Params::from_form(body.as_bytes()).map_err(|e| AppError::new("bad_request", "test").detail(e))?;
        Grant::from_params(&p, &LIFETIMES)
    }

    fn code_and_detail(r: Result<Grant, AppError>) -> (&'static str, String) {
        match r {
            Ok(_) => ("ok", String::new()),
            Err(e) => (e.code, e.detail.unwrap_or_default()),
        }
    }

    #[test]
    fn the_smallest_request_takes_the_defaults() {
        let g = grant("grant_type=client_credentials");
        assert_eq!(g.ok(), Some(Grant { scopes: None, lifetime_s: 3600, client_id: None }));
    }

    #[test]
    fn scope_and_lifetime_are_read() {
        let g = grant("grant_type=client_credentials&scope=orders%3Aread+orders%3Awrite&expires_in=600&client_id=t-devco%2Ferp");
        assert_eq!(
            g.ok(),
            Some(Grant {
                scopes: Some(vec!["orders:read".into(), "orders:write".into()]),
                lifetime_s: 600,
                client_id: Some("t-devco/erp".into()),
            })
        );
    }

    #[test]
    fn only_client_credentials_is_granted() {
        assert_eq!(code_and_detail(grant("scope=orders%3Aread")).0, "bad_request");
        let (code, detail) = code_and_detail(grant("grant_type=password&username=a&password=b"));
        assert_eq!(code, "bad_request");
        assert!(detail.contains("\"password\" is not supported"), "{}", detail);
        assert_eq!(code_and_detail(grant("grant_type=authorization_code&code=x")).0, "bad_request");
    }

    #[test]
    fn a_secret_in_the_body_is_refused() {
        let (code, detail) = code_and_detail(grant("grant_type=client_credentials&client_secret=gkk_abc"));
        assert_eq!(code, "bad_request");
        assert!(detail.contains("bearer"), "{}", detail);
    }

    #[test]
    fn lifetimes_outside_the_window_are_refused() {
        for bad in ["0", "299", "3601", "86400", "-5", "1e3", "60s", " 600", "9999999999"] {
            let body = format!("grant_type=client_credentials&expires_in={}", bad.replace(' ', "+"));
            assert_eq!(code_and_detail(grant(&body)).0, "bad_request", "expires_in={}", bad);
        }
        assert_eq!(grant("grant_type=client_credentials&expires_in=300").map(|g| g.lifetime_s).ok(), Some(300));
        assert_eq!(grant("grant_type=client_credentials&expires_in=3600").map(|g| g.lifetime_s).ok(), Some(3600));
    }

    #[test]
    fn a_malformed_scope_is_refused() {
        assert_eq!(code_and_detail(grant("grant_type=client_credentials&scope=%22quoted%22")).0, "bad_request");
        assert_eq!(code_and_detail(grant("grant_type=client_credentials&scope=+++")).0, "bad_request");
    }

    #[test]
    fn unknown_parameters_are_ignored() {
        assert_eq!(grant("grant_type=client_credentials&audience=orders&resource=x").map(|g| g.scopes).ok(), Some(None));
    }

    #[test]
    fn client_id_must_name_the_key() {
        let client = Client { tenant: "t-devco".into(), name: "erp".into(), scopes: vec![] };
        let named = |id: Option<&str>| Grant { scopes: None, lifetime_s: 3600, client_id: id.map(str::to_string) };
        assert!(named(None).check_client(&client).is_ok());
        assert!(named(Some("t-devco/erp")).check_client(&client).is_ok());
        assert!(named(Some("t-devlab/erp")).check_client(&client).is_err());
        assert!(named(Some("erp")).check_client(&client).is_err());
    }
}
