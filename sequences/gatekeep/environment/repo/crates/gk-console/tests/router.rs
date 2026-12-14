//! The router without a database: authentication, refusals that come before any query, the pages'
//! sign-in redirect and CSRF check. Runs in `cargo test`.
use axum::body::Body;
use gk_console::config::Config;
use gk_console::operators::Registry;
use gk_console::random::sha256_hex;
use gk_console::web::router;
use gk_console::App;
use http::{Request, StatusCode};
use http_body_util::BodyExt;
use std::collections::HashMap;
use std::sync::Arc;
use tower::ServiceExt;

const READER: &str = "gkc_reader-token-for-router-tests-0000";
const WRITER: &str = "gkc_writer-token-for-router-tests-0000";

fn app(read_only: bool) -> Arc<App> {
    let mut vars: HashMap<&str, &str> = HashMap::from([
        // Nothing listens on port 9: every gateway call fails fast, as with no gateway running.
        ("GK_CONSOLE_GATEWAY_ADMIN", "http://127.0.0.1:9"),
        ("GK_CONSOLE_GATEWAY_TIMEOUT_MS", "200"),
        ("GK_ADMIN_TOKEN", "unused"),
    ]);
    if read_only {
        vars.insert("GK_CONSOLE_READ_ONLY", "1");
    }
    let config = Config::from_vars(|k| vars.get(k).map(|v| v.to_string()), None).unwrap();
    let operators = Registry::parse(&format!(
        "[[operator]]\nname = \"support:reader\"\ntoken_sha256 = \"{}\"\ncan = [\"read\"]\n\n\
         [[operator]]\nname = \"am:writer\"\ntoken_sha256 = \"{}\"\ncan = [\"read\", \"tenants\", \"settings\"]\nsettings = [\"billing\"]\n",
        sha256_hex(READER),
        sha256_hex(WRITER)
    ))
    .unwrap();
    App::new(config, operators)
}

async fn call(app: &Arc<App>, req: Request<Body>) -> (StatusCode, http::HeaderMap, String) {
    let resp = router(app.clone()).oneshot(req).await.unwrap();
    let status = resp.status();
    let headers = resp.headers().clone();
    let body = resp.into_body().collect().await.unwrap().to_bytes();
    (status, headers, String::from_utf8_lossy(&body).to_string())
}

fn get(path: &str, token: Option<&str>) -> Request<Body> {
    let mut b = Request::builder().method("GET").uri(path);
    if let Some(t) = token {
        b = b.header("authorization", format!("Bearer {}", t));
    }
    b.body(Body::empty()).unwrap()
}

fn send(method: &str, path: &str, token: &str, body: &str) -> Request<Body> {
    Request::builder()
        .method(method)
        .uri(path)
        .header("authorization", format!("Bearer {}", token))
        .header("content-type", "application/json")
        .body(Body::from(body.to_string()))
        .unwrap()
}

fn code(body: &str) -> String {
    let v: serde_json::Value = serde_json::from_str(body).unwrap_or_default();
    v["error"]["code"].as_str().unwrap_or("").to_string()
}

#[tokio::test]
async fn healthz_needs_no_token() {
    let (status, _, body) = call(&app(false), get("/healthz", None)).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body, "ok");
}

#[tokio::test]
async fn the_api_needs_an_operator_token() {
    let a = app(false);
    let (status, headers, body) = call(&a, get("/api/v1/tenants", None)).await;
    assert_eq!(status, StatusCode::UNAUTHORIZED);
    assert_eq!(code(&body), "unauthorized");
    assert!(headers.get("www-authenticate").is_some());
    let (status, _, body) = call(&a, get("/api/v1/tenants", Some("gkc_not-an-operator"))).await;
    assert_eq!(status, StatusCode::UNAUTHORIZED, "{}", body);
}

#[tokio::test]
async fn capabilities_are_checked_before_the_database() {
    let a = app(false);
    let (status, _, body) = call(&a, send("POST", "/api/v1/tenants", READER, r#"{"id": "t-x", "name": "X", "plan": "basic"}"#)).await;
    assert_eq!(status, StatusCode::FORBIDDEN);
    assert_eq!(code(&body), "forbidden");
    let (status, _, body) = call(&a, send("PUT", "/api/v1/plans/basic/scopes/orders:read", WRITER, "")).await;
    assert_eq!(status, StatusCode::FORBIDDEN, "{}", body);
    let (status, _, body) = call(&a, send("POST", "/api/v1/credentials/token:t-1/revoke", WRITER, "{}")).await;
    assert_eq!(status, StatusCode::FORBIDDEN, "{}", body);
}

#[tokio::test]
async fn a_read_only_console_refuses_writes() {
    let a = app(true);
    let (status, _, body) = call(&a, send("PUT", "/api/v1/tenants/t-devco/settings/billing.invoice_day", WRITER, r#"{"value": "15"}"#)).await;
    assert_eq!(status, StatusCode::FORBIDDEN);
    assert_eq!(code(&body), "read_only");
    let (status, _, body) = call(&a, send("PATCH", "/api/v1/tenants/t-devco", WRITER, r#"{"name": "Dev"}"#)).await;
    assert_eq!(code(&body), "read_only", "{} {}", status, body);
}

#[tokio::test]
async fn malformed_bodies_are_refused() {
    let a = app(false);
    let (status, _, body) = call(&a, send("PATCH", "/api/v1/tenants/t-devco", WRITER, r#"{"tier": "gold"}"#)).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(code(&body), "bad_request");
    let (_, _, body) = call(&a, send("PUT", "/api/v1/tenants/t-devco/settings/billing.invoice_day", WRITER, "15")).await;
    assert_eq!(code(&body), "bad_request");
}

#[tokio::test]
async fn unknown_routes() {
    let a = app(false);
    let (status, _, body) = call(&a, get("/api/v1/nothing-here", Some(READER))).await;
    assert_eq!(status, StatusCode::NOT_FOUND);
    assert_eq!(code(&body), "route_not_found");
    let (status, _, body) = call(&a, get("/ui/nothing-here", None)).await;
    assert_eq!(status, StatusCode::NOT_FOUND);
    assert!(body.starts_with("<!doctype html>"));
}

#[tokio::test]
async fn pages_send_strangers_to_sign_in() {
    let a = app(false);
    let (status, headers, _) = call(&a, get("/ui/tenants", None)).await;
    assert_eq!(status, StatusCode::SEE_OTHER);
    assert_eq!(headers.get("location").unwrap(), "/ui/login");
    let (status, _, body) = call(&a, get("/ui/login", None)).await;
    assert_eq!(status, StatusCode::OK);
    assert!(body.contains("name=\"token\""));
    assert!(!body.contains(READER));
}

#[tokio::test]
async fn signing_in_sets_a_strict_cookie_and_forms_need_csrf() {
    let a = app(false);
    let login = Request::builder()
        .method("POST")
        .uri("/ui/login")
        .header("content-type", "application/x-www-form-urlencoded")
        .body(Body::from(format!("token={}", WRITER)))
        .unwrap();
    let (status, headers, _) = call(&a, login).await;
    assert_eq!(status, StatusCode::SEE_OTHER);
    let cookie = headers.get("set-cookie").unwrap().to_str().unwrap().to_string();
    assert!(cookie.contains("HttpOnly") && cookie.contains("SameSite=Strict"), "{}", cookie);
    assert!(!cookie.contains(WRITER), "the token never goes in the cookie");
    let session = cookie.split(';').next().unwrap().to_string();

    let post = Request::builder()
        .method("POST")
        .uri("/ui/tenants/t-devco/settings")
        .header("cookie", &session)
        .header("content-type", "application/x-www-form-urlencoded")
        .body(Body::from("csrf=wrong&key=billing.invoice_day&value=15"))
        .unwrap();
    let (status, _, body) = call(&a, post).await;
    assert_eq!(status, StatusCode::FORBIDDEN, "{}", body);
    assert!(body.contains("csrf"));

    let bad_login = Request::builder()
        .method("POST")
        .uri("/ui/login")
        .header("content-type", "application/x-www-form-urlencoded")
        .body(Body::from("token=gkc_nobody"))
        .unwrap();
    let (status, headers, _) = call(&a, bad_login).await;
    assert_eq!(status, StatusCode::UNAUTHORIZED);
    assert!(headers.get("set-cookie").is_none());
}
