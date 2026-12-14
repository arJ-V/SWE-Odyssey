//! `POST /oauth/token` against a running gateway and its database (the workstation's: `bin/gatectl
//! up`, the PG* settings): issuance, its refusals, scopes frozen at issue, and a key rotation lived
//! through end to end (ADR 0014, runbook key-rotation.md). Slow and stateful, so `#[ignore]`d:
//! `cargo test -p gatekeep -- --ignored` (runbook release.md).
//!
//! Each test makes a throwaway tenant (`t-oauth-test-<pid>-<n>`) on a throwaway plan, with its own
//! token key and API key, and removes its rows afterwards. The gateway is found at `GK_PROXY_ADDR`
//! and `GK_ADMIN_ADDR` (defaults 127.0.0.1:8080 and :9901).
use gk_auth::apikey;
use serde_json::Value;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Duration;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio_postgres::Client;

static N: AtomicUsize = AtomicUsize::new(0);
/// One test at a time: they share the gateway's snapshot and its notifications.
static SERIAL: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());
const PLAN_SCOPES: &[&str] = &["orders:read", "orders:write", "files:read"];
const KEY_SCOPES: &[&str] = &["orders:read", "orders:write", "files:read", "support:read"];
const FORM: &str = "application/x-www-form-urlencoded";

fn proxy_addr() -> String {
    std::env::var("GK_PROXY_ADDR").unwrap_or_else(|_| "127.0.0.1:8080".into())
}

fn random_hex(bytes: usize) -> String {
    use std::io::Read;
    let mut buf = vec![0u8; bytes];
    std::fs::File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut buf)).expect("/dev/urandom");
    buf.iter().map(|b| format!("{:02x}", b)).collect()
}

#[derive(Debug)]
struct Reply {
    status: u16,
    headers: Vec<(String, String)>,
    body: Vec<u8>,
}

impl Reply {
    fn header(&self, name: &str) -> Option<&str> {
        self.headers.iter().find(|(n, _)| n.eq_ignore_ascii_case(name)).map(|(_, v)| v.as_str())
    }
    fn json(&self) -> Value {
        serde_json::from_slice(&self.body).unwrap_or(Value::Null)
    }
    fn code(&self) -> String {
        self.json()["error"]["code"].as_str().unwrap_or("").to_string()
    }
    fn text(&self) -> String {
        String::from_utf8_lossy(&self.body).into_owned()
    }
}

fn unchunk(mut raw: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    loop {
        let Some(eol) = raw.windows(2).position(|w| w == b"\r\n") else { break };
        let size = std::str::from_utf8(&raw[..eol]).ok().and_then(|s| usize::from_str_radix(s.split(';').next().unwrap_or("").trim(), 16).ok());
        let Some(size) = size.filter(|s| *s > 0) else { break };
        let start = eol + 2;
        out.extend_from_slice(&raw[start..(start + size).min(raw.len())]);
        raw = &raw[(start + size + 2).min(raw.len())..];
    }
    out
}

/// One HTTP/1.1 exchange, `Connection: close`.
async fn http(method: &str, path: &str, headers: &[(&str, &str)], body: &[u8]) -> Reply {
    let mut s = tokio::net::TcpStream::connect(proxy_addr()).await.expect("the gateway (bin/gatectl up)");
    let mut req = format!("{} {} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\nContent-Length: {}\r\n", method, path, body.len());
    for (n, v) in headers {
        req.push_str(&format!("{}: {}\r\n", n, v));
    }
    req.push_str("\r\n");
    s.write_all(req.as_bytes()).await.expect("write");
    s.write_all(body).await.expect("write body");
    let mut raw = Vec::new();
    s.read_to_end(&mut raw).await.expect("read");
    let split = raw.windows(4).position(|w| w == b"\r\n\r\n").expect("a header block");
    let head = String::from_utf8_lossy(&raw[..split]).into_owned();
    let mut lines = head.split("\r\n");
    let status = lines.next().and_then(|l| l.split(' ').nth(1)).and_then(|c| c.parse().ok()).expect("a status line");
    let headers: Vec<(String, String)> =
        lines.filter_map(|l| l.split_once(':')).map(|(n, v)| (n.trim().to_string(), v.trim().to_string())).collect();
    let mut body = raw[split + 4..].to_vec();
    if headers.iter().any(|(n, v)| n.eq_ignore_ascii_case("transfer-encoding") && v.eq_ignore_ascii_case("chunked")) {
        body = unchunk(&body);
    }
    Reply { status, headers, body }
}

async fn token_request(bearer: &str, content_type: &str, body: &str) -> Reply {
    let auth = format!("Bearer {}", bearer);
    http("POST", "/oauth/token", &[("Authorization", &auth), ("Content-Type", content_type)], body.as_bytes()).await
}

async fn get(path: &str, bearer: &str) -> Reply {
    let auth = format!("Bearer {}", bearer);
    http("GET", path, &[("Authorization", &auth)], b"").await
}

struct Fixture {
    db: Client,
    tenant: String,
    plan: String,
    key: String,
}

impl Fixture {
    async fn new() -> Fixture {
        let n = N.fetch_add(1, Ordering::SeqCst);
        let tenant = format!("t-oauth-test-{}-{}", std::process::id(), n);
        let plan = format!("oauth_test_{}_{}", std::process::id(), n);
        let key = format!("gkk_{}", random_hex(20));
        let db = gk_core::db::connect().await.expect("a database (PG* settings)");
        let plan_rows: Vec<String> = PLAN_SCOPES.iter().map(|s| format!("('{}', '{}')", plan, s)).collect();
        let key_scopes: Vec<String> = KEY_SCOPES.iter().map(|s| format!("'{}'", s)).collect();
        db.batch_execute(&format!(
            "INSERT INTO gk.plan_scopes (plan, scope) VALUES {plan_rows}; \
             INSERT INTO gk.tenants (id, name, plan) VALUES ('{tenant}', 'OAuth test', '{plan}'); \
             INSERT INTO gk.token_keys (tenant, kid, secret, active) VALUES ('{tenant}', 'k1', decode('{secret}', 'hex'), true); \
             INSERT INTO gk.api_keys (key_hash, tenant, name, scopes) VALUES ('{hash}', '{tenant}', 'pos', ARRAY[{scopes}]); \
             SELECT pg_notify('gk_config', 'credentials');",
            plan_rows = plan_rows.join(", "),
            secret = random_hex(32),
            hash = apikey::hash(&key),
            scopes = key_scopes.join(", "),
        ))
        .await
        .expect("fixture rows");
        let f = Fixture { db, tenant, plan, key };
        f.until_issuing().await;
        f
    }

    async fn notify(&self) {
        self.db.batch_execute("SELECT pg_notify('gk_config', 'credentials')").await.expect("notify");
    }

    /// Wait (bounded) until the gateway's snapshot holds this tenant's current keys: the issue
    /// answers 200 once it does.
    async fn until_issuing(&self) -> Reply {
        let mut last = None;
        for _ in 0..50 {
            let r = token_request(&self.key, FORM, "grant_type=client_credentials").await;
            if r.status == 200 {
                return r;
            }
            last = Some(r);
            tokio::time::sleep(Duration::from_millis(100)).await;
        }
        panic!("the gateway never issued for {}: {:?}", self.tenant, last.map(|r| (r.status, r.text())));
    }

    async fn until_status(&self, path: &str, bearer: &str, want: u16) -> Reply {
        let mut r = get(path, bearer).await;
        for _ in 0..50 {
            if r.status == want {
                break;
            }
            tokio::time::sleep(Duration::from_millis(100)).await;
            r = get(path, bearer).await;
        }
        r
    }

    fn orders(&self, n: u32) -> String {
        format!("/t/{}/orders/{}", self.tenant, n)
    }

    async fn cleanup(self) {
        let t = &self.tenant;
        self.db
            .batch_execute(&format!(
                "DELETE FROM gk.token_children WHERE tenant = '{t}'; DELETE FROM gk.tokens WHERE tenant = '{t}'; \
                 DELETE FROM gk.api_keys WHERE tenant = '{t}'; DELETE FROM gk.token_keys WHERE tenant = '{t}'; \
                 DELETE FROM gk.tenants WHERE id = '{t}'; DELETE FROM gk.plan_scopes WHERE plan = '{}'; \
                 SELECT pg_notify('gk_config', 'credentials');",
                self.plan
            ))
            .await
            .expect("cleanup");
    }
}

#[tokio::test]
#[ignore]
async fn an_api_key_is_issued_a_root_token_the_gateway_accepts() {
    let _one = SERIAL.lock().await;
    let f = Fixture::new().await;
    let r = token_request(&f.key, FORM, "grant_type=client_credentials").await;
    assert_eq!(r.status, 200, "{}", r.text());
    assert_eq!(r.header("cache-control"), Some("no-store"));
    assert_eq!(r.header("pragma"), Some("no-cache"));
    let body = r.json();
    assert_eq!(body["token_type"], "Bearer");
    assert_eq!(body["expires_in"], 3600);
    assert_eq!(body["scope"], "files:read orders:read orders:write", "support:read is on the key, not in the plan");
    let token = body["access_token"].as_str().unwrap_or("").to_string();
    assert!(token.starts_with("gk1."), "{}", token);

    let served = get(&f.orders(1), &token).await;
    assert_eq!(served.status, 200, "the issued token on the tenant's own orders: {}", served.text());

    let rows = f
        .db
        .query("SELECT sub, scopes, exp - issued_at, revoked FROM gk.tokens WHERE tenant = $1", &[&f.tenant])
        .await
        .expect("gk.tokens");
    let last = rows.iter().map(|r| (r.get::<_, String>(0), r.get::<_, Vec<String>>(1), r.get::<_, i64>(2), r.get::<_, bool>(3))).last();
    assert_eq!(
        last,
        Some(("client:pos".to_string(), vec!["files:read".to_string(), "orders:read".into(), "orders:write".into()], 3600, false)),
        "the record of issue"
    );
    f.cleanup().await;
}

#[tokio::test]
#[ignore]
async fn what_is_not_a_client_credentials_request_is_refused() {
    let _one = SERIAL.lock().await;
    let f = Fixture::new().await;
    let cases = [
        ("grant_type=password&username=a&password=b", FORM, 400, "bad_request"),
        ("grant_type=client_credentials&scope=support%3Aread", FORM, 400, "bad_request"),
        ("grant_type=client_credentials&client_secret=x", FORM, 400, "bad_request"),
        ("grant_type=client_credentials&expires_in=7200", FORM, 400, "bad_request"),
        ("grant_type=client_credentials&client_id=t-devlab%2Fpos", FORM, 400, "bad_request"),
        ("grant_type=client_credentials", "text/plain", 400, "bad_request"),
        ("grant_type=client_credentials&grant_type=client_credentials", FORM, 400, "bad_request"),
    ];
    for (body, ct, status, code) in cases {
        let r = token_request(&f.key, ct, body).await;
        assert_eq!((r.status, r.code()), (status, code.to_string()), "{} ({}): {}", body, ct, r.text());
    }
    let plan = token_request(&f.key, FORM, "grant_type=client_credentials&scope=support%3Aread").await;
    assert!(plan.text().contains("plan"), "the refusal says why: {}", plan.text());

    let none = http("POST", "/oauth/token", &[("Content-Type", FORM)], b"grant_type=client_credentials").await;
    assert_eq!((none.status, none.code()), (401, "token_required".to_string()));

    let issued = f.until_issuing().await.json()["access_token"].as_str().unwrap_or("").to_string();
    let by_token = token_request(&issued, FORM, "grant_type=client_credentials").await;
    assert_eq!((by_token.status, by_token.code()), (401, "credential_not_accepted".to_string()), "a token is not a client");

    let json = token_request(&f.key, "application/json", r#"{"grant_type":"client_credentials","scope":"orders:read","expires_in":600}"#).await;
    assert_eq!((json.status, json.json()["scope"].clone(), json.json()["expires_in"].clone()), (200, "orders:read".into(), 600.into()));
    f.cleanup().await;
}

#[tokio::test]
#[ignore]
async fn the_plans_scopes_are_read_at_issue_and_frozen_in_the_token() {
    let _one = SERIAL.lock().await;
    let f = Fixture::new().await;
    let before = f.until_issuing().await.json();
    assert_eq!(before["scope"], "files:read orders:read orders:write");
    // The plan loses files:read. No notification is needed: the issuer reads the plan at issue.
    f.db.execute("DELETE FROM gk.plan_scopes WHERE plan = $1 AND scope = 'files:read'", &[&f.plan]).await.expect("plan change");
    let after = token_request(&f.key, FORM, "grant_type=client_credentials").await.json();
    assert_eq!(after["scope"], "orders:read orders:write");
    let rows = f
        .db
        .query("SELECT scopes FROM gk.tokens WHERE tenant = $1 ORDER BY issued_at, jti", &[&f.tenant])
        .await
        .expect("gk.tokens");
    let with_files = rows.iter().filter(|r| r.get::<_, Vec<String>>(0).contains(&"files:read".to_string())).count();
    assert!(with_files >= 1, "the token issued before the change keeps files:read");
    let token = before["access_token"].as_str().unwrap_or("");
    assert_eq!(get(&f.orders(2), token).await.status, 200, "and keeps working");
    f.cleanup().await;
}

#[tokio::test]
#[ignore]
async fn a_rotation_keeps_issued_roots_and_their_children_until_the_old_key_is_retired() {
    let _one = SERIAL.lock().await;
    let f = Fixture::new().await;
    let t1 = f.until_issuing().await.json()["access_token"].as_str().unwrap_or("").to_string();

    // gatectl credentials rotate-key, as SQL.
    f.db.batch_execute(&format!(
        "UPDATE gk.token_keys SET active = false WHERE tenant = '{t}' AND kid = 'k1'; \
         INSERT INTO gk.token_keys (tenant, kid, secret, active) VALUES ('{t}', 'k2', decode('{s}', 'hex'), true);",
        t = f.tenant,
        s = random_hex(32)
    ))
    .await
    .expect("rotate");
    f.notify().await;
    let t2 = f.until_issuing().await.json()["access_token"].as_str().unwrap_or("").to_string();
    assert_ne!(t1, t2);

    assert_eq!(get(&f.orders(3), &t1).await.status, 200, "a root under the now verify-only key");
    let child = http(
        "POST",
        "/v1/tokens/child",
        &[("Authorization", &format!("Bearer {}", t1)), ("Content-Type", "application/json")],
        br#"{"scopes": ["orders:read"], "expires_in_s": 600, "label": "night-run"}"#,
    )
    .await;
    assert_eq!(child.status, 200, "a child of a root under the verify-only key: {}", child.text());
    let child = child.json()["token"].as_str().unwrap_or("").to_string();
    assert_eq!(get(&f.orders(4), &child).await.status, 200, "that child, used");
    assert_eq!(get(&f.orders(5), &t2).await.status, 200, "a root under the new key");

    // gatectl credentials retire-key k1.
    f.db.execute("UPDATE gk.token_keys SET retired = true WHERE tenant = $1 AND kid = 'k1'", &[&f.tenant]).await.expect("retire");
    f.notify().await;
    let gone = f.until_status(&f.orders(6), &t1, 401).await;
    assert_eq!((gone.status, gone.code()), (401, "token_invalid".to_string()), "a root under the retired key");
    assert_eq!(get(&f.orders(7), &t2).await.status, 200, "the new key's tokens are untouched");
    f.cleanup().await;
}

#[tokio::test]
#[ignore]
async fn a_key_revoked_moments_ago_is_issued_nothing() {
    let _one = SERIAL.lock().await;
    let f = Fixture::new().await;
    // Revoked in the database, not yet notified: the snapshot still authenticates the key, the
    // issuing transaction does not find it.
    f.db.execute("UPDATE gk.api_keys SET revoked = true WHERE tenant = $1", &[&f.tenant]).await.expect("revoke");
    let r = token_request(&f.key, FORM, "grant_type=client_credentials").await;
    assert_eq!((r.status, r.code()), (401, "key_invalid".to_string()), "{}", r.text());
    let issued: i64 = f
        .db
        .query_one("SELECT count(*) FROM gk.tokens WHERE tenant = $1 AND issued_at > 0 AND sub = 'client:pos'", &[&f.tenant])
        .await
        .map(|row| row.get(0))
        .unwrap_or(-1);
    assert_eq!(issued, 1, "only the fixture's own first issue is on record");
    f.cleanup().await;
}
