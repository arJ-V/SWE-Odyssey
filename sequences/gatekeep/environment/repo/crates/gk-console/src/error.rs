//! The console's errors. Every handler returns `ConsoleError`; its code is one of `CODES`, which
//! gives the HTTP status and the message, and docs/console/api.md lists them. Unlike the gateway's
//! errors (ADR 0006), a console error shows its detail: everyone who can reach the console is staff
//! with an operator token, and the detail is what tells them which row or field was wrong.
//!
//! JSON: `{"error": {"code": "...", "message": "...", "detail": "..."}}`. HTML pages render the same
//! three fields in an error box (web/ui.rs).
use axum::response::{IntoResponse, Response};
use http::{HeaderValue, StatusCode};
use serde::Serialize;

/// Code, status, message.
pub const CODES: &[(&str, u16, &str)] = &[
    ("bad_request", 400, "the request is malformed"),
    ("invalid_id", 400, "an identifier does not have the expected form"),
    ("invalid_setting_key", 400, "setting keys are dotted lower-case words"),
    ("invalid_setting_value", 400, "setting values are one line of printable text"),
    ("unknown_scope", 400, "a scope is not in the scope catalog"),
    ("unknown_plan", 400, "no plan by that name grants any scope"),
    ("scope_outside_plan", 400, "a credential may not carry a scope its tenant's plan does not grant"),
    ("unauthorized", 401, "a console operator token is required"),
    ("forbidden", 403, "this operator may not do that"),
    ("namespace_forbidden", 403, "this operator may not write settings in that namespace"),
    ("read_only", 403, "this console is read-only"),
    ("csrf", 403, "the form is stale; reload the page and submit it again"),
    ("not_found", 404, "no such object"),
    ("route_not_found", 404, "no such console page or API route"),
    ("conflict", 409, "the object already exists or was changed concurrently"),
    ("not_revocable", 409, "the credential is already revoked or cannot be revoked"),
    ("payload_too_large", 413, "the request body is too large"),
    ("database_error", 500, "the database refused the operation"),
    ("internal", 500, "internal error"),
    ("gateway_unavailable", 502, "the gateway's admin listener did not answer"),
    ("database_unavailable", 503, "the database is unavailable"),
];

/// The entry of `code`; an unknown code is reported as `internal` (a bug in the console).
pub fn entry(code: &str) -> (&'static str, u16, &'static str) {
    CODES
        .iter()
        .find(|(c, _, _)| *c == code)
        .copied()
        .unwrap_or(("internal", 500, "internal error"))
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ConsoleError {
    pub code: &'static str,
    pub detail: String,
}

impl ConsoleError {
    pub fn new(code: &'static str) -> Self {
        ConsoleError { code: entry(code).0, detail: String::new() }
    }

    pub fn detail(mut self, detail: impl Into<String>) -> Self {
        self.detail = detail.into();
        self
    }

    pub fn status(&self) -> StatusCode {
        StatusCode::from_u16(entry(self.code).1).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR)
    }

    pub fn message(&self) -> &'static str {
        entry(self.code).2
    }

    pub fn not_found(what: impl Into<String>) -> Self {
        ConsoleError::new("not_found").detail(what)
    }

    pub fn bad_request(what: impl Into<String>) -> Self {
        ConsoleError::new("bad_request").detail(what)
    }

    pub fn forbidden(what: impl Into<String>) -> Self {
        ConsoleError::new("forbidden").detail(what)
    }
}

impl std::fmt::Display for ConsoleError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        if self.detail.is_empty() {
            write!(f, "{}: {}", self.code, self.message())
        } else {
            write!(f, "{}: {} ({})", self.code, self.message(), self.detail)
        }
    }
}

impl std::error::Error for ConsoleError {}

/// SQLSTATE classes the console tells apart: a unique or foreign key violation is a conflict the
/// operator can resolve; a lost connection is the database being unavailable; anything else is
/// reported with the server's message.
impl From<tokio_postgres::Error> for ConsoleError {
    fn from(e: tokio_postgres::Error) -> Self {
        if e.is_closed() {
            return ConsoleError::new("database_unavailable").detail("the connection to the database was closed");
        }
        match e.as_db_error() {
            Some(db) => {
                let state = db.code().code();
                let code = match state {
                    "23505" | "23P01" => "conflict",
                    "40001" | "40P01" => "conflict",
                    "23503" | "23502" | "23514" | "22P02" | "22001" => "bad_request",
                    "42501" => "forbidden",
                    "57P01" | "57P02" | "57P03" | "08000" | "08003" | "08006" => "database_unavailable",
                    _ => "database_error",
                };
                ConsoleError::new(code).detail(format!("{} (SQLSTATE {})", db.message(), state))
            }
            None => ConsoleError::new("database_unavailable").detail(e.to_string()),
        }
    }
}

#[derive(Serialize)]
struct Body<'a> {
    error: Inner<'a>,
}

#[derive(Serialize)]
struct Inner<'a> {
    code: &'a str,
    message: &'a str,
    #[serde(skip_serializing_if = "str::is_empty")]
    detail: &'a str,
}

impl ConsoleError {
    /// The JSON body of this error.
    pub fn to_json(&self) -> String {
        serde_json::to_string(&Body { error: Inner { code: self.code, message: self.message(), detail: &self.detail } })
            .unwrap_or_else(|_| "{\"error\":{\"code\":\"internal\",\"message\":\"internal error\"}}".to_string())
    }
}

impl IntoResponse for ConsoleError {
    fn into_response(self) -> Response {
        let mut resp = Response::new(axum::body::Body::from(self.to_json()));
        *resp.status_mut() = self.status();
        resp.headers_mut().insert(http::header::CONTENT_TYPE, HeaderValue::from_static("application/json"));
        if self.code == "unauthorized" {
            resp.headers_mut().insert(http::header::WWW_AUTHENTICATE, HeaderValue::from_static("Bearer realm=\"gk-console\""));
        }
        resp
    }
}

pub type Result<T> = std::result::Result<T, ConsoleError>;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_code_is_listed_once() {
        let mut seen = std::collections::BTreeSet::new();
        for (code, status, message) in CODES {
            assert!(seen.insert(*code), "{} listed twice", code);
            assert!((400..600).contains(status), "{}: status {}", code, status);
            assert!(!message.is_empty());
        }
    }

    #[test]
    fn unknown_codes_are_internal() {
        let e = ConsoleError::new("no_such_code");
        assert_eq!(e.code, "internal");
        assert_eq!(e.status(), StatusCode::INTERNAL_SERVER_ERROR);
    }

    #[test]
    fn json_shows_the_detail_only_when_there_is_one() {
        let bare = ConsoleError::new("not_found").to_json();
        assert!(!bare.contains("detail"), "{}", bare);
        let with = ConsoleError::not_found("tenant t-x").to_json();
        let v: serde_json::Value = serde_json::from_str(&with).unwrap();
        assert_eq!(v["error"]["code"], "not_found");
        assert_eq!(v["error"]["detail"], "tenant t-x");
        assert_eq!(v["error"]["message"], "no such object");
    }

    #[test]
    fn unauthorized_asks_for_a_bearer() {
        let resp = ConsoleError::new("unauthorized").into_response();
        assert_eq!(resp.status(), StatusCode::UNAUTHORIZED);
        assert!(resp.headers().get(http::header::WWW_AUTHENTICATE).is_some());
    }
}
