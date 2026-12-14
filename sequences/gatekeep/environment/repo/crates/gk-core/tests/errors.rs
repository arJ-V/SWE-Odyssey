//! Error rendering (ADR 0006): what a client receives for an `AppError`, whichever slot or handler
//! refused. The body is `{"error": {"code", "message", "correlation_id"}}`, the status and headers
//! come from the code's entry in errors/taxonomy.toml, and the private detail stays private unless
//! the entry exposes it. Partners' clients, the SDKs and the access records all read this shape.
//!
//! The first tests render against a taxonomy written here; the last ones hold the repository's
//! errors/taxonomy.toml to what `render` can do with it.
use axum::response::IntoResponse;
use gk_core::config::ConfigRows;
use gk_core::error::{render, AppError, ErrorReport, Taxonomy};
use gk_core::snapshot::{self, Snapshot};
use http::header::{CONTENT_TYPE, RETRY_AFTER, WWW_AUTHENTICATE};
use serde_json::Value;
use std::path::Path;
use std::sync::Once;

const TAXONOMY: &str = r#"
[route_not_found]
status = 404
message = "No route matches this path."

[bad_request]
status = 400
message = "The request is malformed."
expose_detail = true

[token_invalid]
status = 401
message = "The token is not valid."
www_authenticate = "Bearer"

[admin_window_exceeded]
status = 429
message = "Too many admin requests; retry later."
retry_after = true

[upstream_unavailable]
status = 502
message = "The service behind this route did not answer."

[odd_status]
status = 1000
message = "Not an HTTP status."
"#;

/// Every test of this file renders against the same snapshot, installed once.
fn installed() {
    static ONCE: Once = Once::new();
    ONCE.call_once(|| {
        let mut rows = ConfigRows::default();
        rows.taxonomy = toml::from_str(TAXONOMY).unwrap_or_else(|e| panic!("taxonomy: {}", e));
        snapshot::install(Snapshot::from_rows(1, rows));
    });
}

struct Rendered {
    status: u16,
    content_type: Option<String>,
    retry_after: Option<String>,
    challenge: Option<String>,
    body: Value,
}

fn rendered(err: &AppError, correlation: &str) -> Rendered {
    installed();
    let resp = render(err, correlation);
    let header = |n: http::header::HeaderName| resp.headers().get(n).and_then(|v| v.to_str().ok()).map(str::to_string);
    let (content_type, retry_after, challenge) = (header(CONTENT_TYPE), header(RETRY_AFTER), header(WWW_AUTHENTICATE));
    let status = resp.status().as_u16();
    let runtime = tokio::runtime::Builder::new_current_thread().build().unwrap_or_else(|e| panic!("runtime: {}", e));
    let bytes = runtime.block_on(http_body_util::BodyExt::collect(resp.into_body())).map(|c| c.to_bytes()).unwrap_or_default();
    let body = serde_json::from_slice(&bytes).unwrap_or(Value::Null);
    Rendered { status, content_type, retry_after, challenge, body }
}

#[test]
fn the_body_names_the_code_its_public_message_and_the_correlation_id() {
    let r = rendered(&AppError::new("route_not_found", "normalize"), "gk-0000abcd-00000001");
    assert_eq!(r.status, 404);
    assert_eq!(r.content_type.as_deref(), Some("application/json"));
    assert_eq!(
        r.body,
        serde_json::json!({ "error": { "code": "route_not_found", "message": "No route matches this path.", "correlation_id": "gk-0000abcd-00000001" } })
    );
}

#[test]
fn the_error_object_has_exactly_the_documented_keys() {
    let r = rendered(&AppError::new("token_invalid", "auth").detail("signature"), "c-1");
    let keys: Vec<&str> = r.body["error"].as_object().map(|o| o.keys().map(String::as_str).collect()).unwrap_or_default();
    assert_eq!(keys, ["code", "correlation_id", "message"], "detail is private for this code");
    assert_eq!(r.body.as_object().map(|o| o.len()), Some(1), "nothing beside \"error\"");
}

#[test]
fn private_detail_never_reaches_the_client_unless_the_entry_exposes_it() {
    let hidden = rendered(&AppError::new("upstream_unavailable", "proxy").detail("connect 127.0.0.1:9001: refused"), "c-2");
    assert_eq!(hidden.status, 502);
    assert!(!hidden.body.to_string().contains("127.0.0.1"), "{}", hidden.body);
    let shown = rendered(&AppError::new("bad_request", "proxy").detail("request target"), "c-3");
    assert_eq!(shown.status, 400);
    assert_eq!(shown.body["error"]["detail"], "request target");
    let none = rendered(&AppError::new("bad_request", "proxy"), "c-4");
    assert!(none.body["error"].get("detail").is_none(), "no detail, no key: {}", none.body);
}

#[test]
fn retry_after_is_sent_in_whole_seconds_only_where_the_entry_asks_for_it() {
    let r = rendered(&AppError::new("admin_window_exceeded", "limits").retry_after(42), "c-5");
    assert_eq!(r.status, 429);
    assert_eq!(r.retry_after.as_deref(), Some("42"));
    let without = rendered(&AppError::new("admin_window_exceeded", "limits"), "c-6");
    assert_eq!(without.retry_after, None, "no value, no header");
    let not_asked = rendered(&AppError::new("upstream_unavailable", "proxy").retry_after(5), "c-7");
    assert_eq!(not_asked.retry_after, None, "the entry decides, not the slot");
}

#[test]
fn a_challenge_is_sent_where_the_entry_names_one() {
    let r = rendered(&AppError::new("token_invalid", "auth"), "c-8");
    assert_eq!(r.status, 401);
    assert_eq!(r.challenge.as_deref(), Some("Bearer"));
    let none = rendered(&AppError::new("route_not_found", "normalize"), "c-9");
    assert_eq!(none.challenge, None);
}

#[test]
fn a_code_with_no_entry_renders_as_an_internal_error_under_its_own_code() {
    let r = rendered(&AppError::new("not_in_the_taxonomy", "test").detail("secret"), "c-10");
    assert_eq!(r.status, 500);
    assert_eq!(r.body["error"]["code"], "not_in_the_taxonomy");
    assert_eq!(r.body["error"]["message"], "internal error");
    assert!(!r.body.to_string().contains("secret"));
}

#[test]
fn an_entry_with_an_impossible_status_renders_500() {
    let r = rendered(&AppError::new("odd_status", "test"), "c-11");
    assert_eq!(r.status, 500);
    assert_eq!(r.body["error"]["message"], "Not an HTTP status.");
}

#[test]
fn a_slot_leaves_its_error_on_an_empty_response_for_the_trace_slot() {
    let resp = AppError::new("bad_request", "auth").detail("why").retry_after(3).into_response();
    assert_eq!(resp.status().as_u16(), 200, "the status is the trace slot's to set");
    assert!(resp.headers().is_empty());
    let Some(ErrorReport(err)) = resp.extensions().get::<ErrorReport>() else { panic!("no ErrorReport") };
    assert_eq!((err.code, err.slot, err.detail.as_deref(), err.retry_after_s), ("bad_request", "auth", Some("why"), Some(3)));
}

#[test]
fn an_error_displays_as_its_code_and_slot() {
    assert_eq!(AppError::new("token_invalid", "auth").detail("x").to_string(), "token_invalid (auth)");
}

// The repository's taxonomy.

fn repo_taxonomy() -> (String, Taxonomy) {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../errors/taxonomy.toml");
    let text = std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("{}: {}", path.display(), e));
    let t: Taxonomy = toml::from_str(&text).unwrap_or_else(|e| panic!("errors/taxonomy.toml as the gateway reads it: {}", e));
    (text, t)
}

#[test]
fn every_entry_of_the_repository_reads_as_the_gateway_reads_it() {
    let (text, t) = repo_taxonomy();
    let headers = text.lines().filter(|l| l.trim_start().starts_with('[')).count();
    assert_eq!(t.codes.len(), headers, "a table that did not become an entry");
    // Unknown fields are refused when the file is read (`deny_unknown_fields`): a misspelt
    // `retry_afer` would otherwise silently send no header.
    let misspelt: Result<Taxonomy, _> = toml::from_str("[x]\nstatus = 429\nmessage = \"m.\"\nretry_afer = true\n");
    assert!(misspelt.is_err());
}

#[test]
fn every_code_of_the_repository_is_an_error_status_with_a_public_message() {
    let (_, t) = repo_taxonomy();
    for (code, e) in &t.codes {
        assert!((400..=599).contains(&e.status), "{}: status {}", code, e.status);
        assert!(!e.message.trim().is_empty(), "{}: no public message", code);
        assert!(code.chars().all(|c| c.is_ascii_lowercase() || c == '_'), "{}: codes are snake_case", code);
        if let Some(ch) = &e.www_authenticate {
            assert_eq!(e.status, 401, "{}: a challenge belongs on a 401", code);
            assert!(http::HeaderValue::from_str(ch).is_ok(), "{}: the challenge is not a header value", code);
        }
    }
}

#[test]
fn the_codes_every_slot_falls_back_on_are_present() {
    let (_, t) = repo_taxonomy();
    // Codes the gateway's own machinery names whatever the route: rendering, routing, credentials
    // and the proxy's failure. A ticket may add codes; these stay.
    for code in ["internal", "bad_request", "route_not_found", "method_not_allowed", "token_required", "token_invalid", "upstream_unavailable", "admin_unauthorized"] {
        assert!(t.codes.contains_key(code), "errors/taxonomy.toml lost {}", code);
    }
}

#[test]
fn public_messages_are_sentences_without_internals() {
    let (_, t) = repo_taxonomy();
    for (code, e) in &t.codes {
        assert!(e.message.ends_with('.'), "{}: \"{}\"", code, e.message);
        for leak in ["127.0.0.1", ".internal", "gk.", "audit.", "SELECT", "panic"] {
            assert!(!e.message.contains(leak), "{}: the public message names {}", code, leak);
        }
    }
}
