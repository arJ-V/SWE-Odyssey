//! The gateway's outward contracts, end to end against a running gateway, the development
//! upstreams and the database (the workstation's: `bin/gatectl up`, the PG* settings):
//!
//! - the header contract (ADR 0008): upstreams see the gateway's `X-GK-Tenant`, `X-GK-Principal`
//!   and `X-GK-Correlation`, never what a client sent under those names, and the request target
//!   as the client sent it;
//! - error rendering (ADR 0006): every refusal is the house error with the correlation id the
//!   response header carries; an upstream's own failure passes through as the upstream's;
//! - access records (ADR 0010): one row per routed request with who acted, what was decided and
//!   the answer, a refusal with its code;
//! - snapshot rebuilds (ADR 0001): `POST /admin/reload` and a `gk_config` notification each install
//!   a new generation.
//!
//! Slow and stateful, so `#[ignore]`d: `cargo test -p gatekeep -- --ignored` (runbook release.md).
//! Each test makes a throwaway tenant (`t-contract-test-<pid>-<n>`) on a throwaway plan with one API
//! key and removes its rows afterwards; its access records stay, like any traffic. The gateway is
//! found at `GK_PROXY_ADDR` and `GK_ADMIN_ADDR` (defaults 127.0.0.1:8080 and :9901), the admin
//! listener with `GK_ADMIN_TOKEN`.
use gk_auth::apikey;
use serde_json::Value;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Duration;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio_postgres::Client;

static N: AtomicUsize = AtomicUsize::new(0);
/// One test at a time: they share the gateway's snapshot and its notifications.
static SERIAL: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());

fn addr(var: &str, default: &str) -> String {
    std::env::var(var).unwrap_or_else(|_| default.into())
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
    fn text(&self) -> String {
        String::from_utf8_lossy(&self.body).into_owned()
    }
    fn correlation(&self) -> String {
        self.header("x-gk-correlation").unwrap_or("").to_string()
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
async fn http(to: &str, method: &str, target: &str, headers: &[(&str, &str)]) -> Reply {
    let mut s = tokio::net::TcpStream::connect(to).await.unwrap_or_else(|e| panic!("{} (bin/gatectl up): {}", to, e));
    let mut req = format!("{} {} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\nContent-Length: 0\r\n", method, target);
    for (n, v) in headers {
        req.push_str(&format!("{}: {}\r\n", n, v));
    }
    req.push_str("\r\n");
    s.write_all(req.as_bytes()).await.expect("write");
    let mut raw = Vec::new();
    s.read_to_end(&mut raw).await.expect("read");
    let split = raw.windows(4).position(|w| w == b"\r\n\r\n").expect("a header block");
    let head = String::from_utf8_lossy(&raw[..split]).into_owned();
    let mut lines = head.split("\r\n");
    let status = lines.next().and_then(|l| l.split(' ').nth(1)).and_then(|c| c.parse().ok()).expect("a status line");
    let headers: Vec<(String, String)> = lines.filter_map(|l| l.split_once(':')).map(|(n, v)| (n.trim().to_string(), v.trim().to_string())).collect();
    let mut body = raw[split + 4..].to_vec();
    if headers.iter().any(|(n, v)| n.eq_ignore_ascii_case("transfer-encoding") && v.eq_ignore_ascii_case("chunked")) {
        body = unchunk(&body);
    }
    Reply { status, headers, body }
}

async fn proxy(method: &str, target: &str, headers: &[(&str, &str)]) -> Reply {
    http(&addr("GK_PROXY_ADDR", "127.0.0.1:8080"), method, target, headers).await
}

async fn admin(method: &str, target: &str) -> Reply {
    let token = std::env::var("GK_ADMIN_TOKEN").unwrap_or_default();
    http(&addr("GK_ADMIN_ADDR", "127.0.0.1:9901"), method, target, &[("X-GK-Admin-Token", &token)]).await
}

fn well_formed(id: &str) -> bool {
    let parts: Vec<&str> = id.split('-').collect();
    parts.len() == 3 && parts[0] == "gk" && parts[1..].iter().all(|p| p.len() == 8 && p.chars().all(|c| c.is_ascii_hexdigit()))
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
        let tenant = format!("t-contract-test-{}-{}", std::process::id(), n);
        let plan = format!("contract_test_{}_{}", std::process::id(), n);
        let key = format!("gkk_{}", random_hex(20));
        let db = gk_core::db::connect().await.expect("a database (PG* settings)");
        db.batch_execute(&format!(
            "INSERT INTO gk.plan_scopes (plan, scope) VALUES ('{plan}', 'orders:read'); \
             INSERT INTO gk.tenants (id, name, plan) VALUES ('{tenant}', 'Contract test', '{plan}'); \
             INSERT INTO gk.api_keys (key_hash, tenant, name, scopes) VALUES ('{hash}', '{tenant}', 'contract', ARRAY['orders:read']); \
             SELECT pg_notify('gk_config', 'credentials');",
            hash = apikey::hash(&key),
        ))
        .await
        .expect("fixture rows");
        let f = Fixture { db, tenant, plan, key };
        let r = f.until(&f.orders("1"), 200).await;
        assert_eq!(r.status, 200, "the gateway never served {}: {}", f.tenant, r.text());
        f
    }

    fn bearer(&self) -> String {
        format!("Bearer {}", self.key)
    }

    fn orders(&self, rest: &str) -> String {
        format!("/t/{}/orders/{}", self.tenant, rest)
    }

    async fn get(&self, target: &str, extra: &[(&str, &str)]) -> Reply {
        let auth = self.bearer();
        let mut headers = vec![("Authorization", auth.as_str())];
        headers.extend_from_slice(extra);
        proxy("GET", target, &headers).await
    }

    /// Bounded: until `target` answers `want` (the snapshot follows the notification).
    async fn until(&self, target: &str, want: u16) -> Reply {
        let mut r = self.get(target, &[]).await;
        for _ in 0..50 {
            if r.status == want {
                break;
            }
            tokio::time::sleep(Duration::from_millis(100)).await;
            r = self.get(target, &[]).await;
        }
        r
    }

    /// The access records of these correlation ids, waiting (bounded) for the writer's batches.
    async fn records(&self, ids: &[String]) -> Vec<Value> {
        let mut rows = Vec::new();
        for _ in 0..40 {
            rows = self
                .db
                .query(
                    "SELECT row_to_json(a)::text FROM (SELECT correlation_id, method, raw_target, path, route, tier, tenant, actor, \
                     actor_tenant, status, code, decided_by FROM audit.access WHERE correlation_id = ANY($1)) a",
                    &[&ids],
                )
                .await
                .expect("audit.access")
                .iter()
                .map(|r| serde_json::from_str::<Value>(r.get::<_, &str>(0)).unwrap_or(Value::Null))
                .collect();
            if rows.len() >= ids.len() {
                break;
            }
            tokio::time::sleep(Duration::from_millis(100)).await;
        }
        rows
    }

    async fn cleanup(self) {
        let t = &self.tenant;
        self.db
            .batch_execute(&format!(
                "DELETE FROM gk.api_keys WHERE tenant = '{t}'; DELETE FROM gk.tenants WHERE id = '{t}'; \
                 DELETE FROM gk.plan_scopes WHERE plan = '{}'; SELECT pg_notify('gk_config', 'credentials');",
                self.plan
            ))
            .await
            .expect("cleanup");
    }
}

#[tokio::test]
#[ignore]
async fn the_upstream_sees_who_acted_not_who_the_client_claims() {
    let _one = SERIAL.lock().await;
    let f = Fixture::new().await;
    let target = f.orders("7?expand=lines&page=2");
    let r = f
        .get(&target, &[("X-GK-Tenant", "t-someone-else"), ("X-GK-Principal", "key:t-someone-else/admin"), ("X-GK-Correlation", "forged")])
        .await;
    assert_eq!(r.status, 200, "{}", r.text());
    let echo = r.json();
    let seen = &echo["headers"];
    assert_eq!(seen["x-gk-tenant"], f.tenant.as_str());
    assert_eq!(seen["x-gk-principal"], format!("key:{}/contract", f.tenant).as_str());
    assert_eq!(seen["x-gk-correlation"], r.correlation().as_str(), "the upstream and the client hold the same id");
    assert_ne!(seen["x-gk-correlation"], "forged");
    assert_eq!(echo["target"], target.as_str(), "the target reaches the upstream as sent, query included");
    assert_eq!(echo["method"], "GET");
    f.cleanup().await;
}

#[tokio::test]
#[ignore]
async fn only_the_contracts_response_headers_come_back() {
    let _one = SERIAL.lock().await;
    let f = Fixture::new().await;
    let r = f.get(&f.orders("8"), &[]).await;
    assert_eq!(r.status, 200);
    let allowed: Vec<String> = {
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../gateway/headers.toml");
        let h: gk_core::config::HeadersFile = toml::from_str(&std::fs::read_to_string(path).expect("headers.toml")).expect("headers.toml");
        h.pass_response
    };
    // The HTTP stack's own headers and the gateway's correlation id are not the upstream's.
    let stack = ["date", "connection", "transfer-encoding", "x-gk-correlation"];
    for (name, _) in &r.headers {
        let n = name.to_ascii_lowercase();
        assert!(allowed.contains(&n) || stack.contains(&n.as_str()), "{} came back from the upstream", name);
    }
    assert!(r.header("content-type").is_some());
    f.cleanup().await;
}

#[tokio::test]
#[ignore]
async fn every_refusal_is_the_house_error_under_the_responses_correlation_id() {
    let _one = SERIAL.lock().await;
    let f = Fixture::new().await;
    let orders = f.orders("1");
    let cases: Vec<(Reply, u16, &str)> = vec![
        (proxy("GET", "/no/route/here", &[]).await, 404, "route_not_found"),
        (proxy("POST", "/ping", &[]).await, 405, "method_not_allowed"),
        (proxy("GET", &orders, &[]).await, 401, "token_required"),
        (proxy("GET", &orders, &[("Authorization", "Bearer gkk_not-a-key-anyone-holds")]).await, 401, "key_invalid"),
        (proxy("GET", &orders, &[("Authorization", "Bearer gk1.bm90.aXQ")]).await, 401, "token_invalid"),
    ];
    for (r, status, code) in cases {
        assert_eq!(r.status, status, "{}: {}", code, r.text());
        assert_eq!(r.header("content-type"), Some("application/json"), "{}", code);
        let body = r.json();
        assert_eq!(body["error"]["code"], code, "{}", r.text());
        assert!(body["error"]["message"].as_str().map(|m| !m.is_empty()).unwrap_or(false), "{}", r.text());
        assert!(well_formed(&r.correlation()), "{}: {:?}", code, r.correlation());
        assert_eq!(body["error"]["correlation_id"], r.correlation().as_str(), "{}", code);
        if status == 401 && code != "token_required" {
            assert_eq!(r.header("www-authenticate"), Some("Bearer"), "{}", code);
        }
    }
    f.cleanup().await;
}

#[tokio::test]
#[ignore]
async fn an_upstreams_own_failure_passes_through_as_the_upstreams() {
    let _one = SERIAL.lock().await;
    let f = Fixture::new().await;
    let r = f.get(&f.orders("9?gk_status=503"), &[]).await;
    assert_eq!(r.status, 503, "{}", r.text());
    assert!(r.json().get("error").is_none(), "not a gateway refusal: {}", r.text());
    assert!(well_formed(&r.correlation()));
    f.cleanup().await;
}

#[tokio::test]
#[ignore]
async fn each_routed_request_leaves_one_access_record_with_its_answer() {
    let _one = SERIAL.lock().await;
    let f = Fixture::new().await;
    let served = f.get(&f.orders("11?expand=lines"), &[]).await;
    let refused = proxy("GET", &f.orders("12"), &[]).await;
    let failed = f.get(&f.orders("13?gk_status=503"), &[]).await;
    let local = proxy("GET", "/healthz", &[]).await;
    assert_eq!((served.status, refused.status, failed.status, local.status), (200, 401, 503, 200));
    let ids = vec![served.correlation(), refused.correlation(), failed.correlation()];
    let rows = f.records(&ids).await;
    let by_id = |id: &str| rows.iter().find(|r| r["correlation_id"] == id).cloned().unwrap_or(Value::Null);

    let s = by_id(&ids[0]);
    assert_eq!(s["status"], 200, "{}", s);
    assert_eq!(s["code"], Value::Null);
    assert_eq!(s["actor"], format!("key:{}/contract", f.tenant).as_str());
    assert_eq!(s["actor_tenant"], f.tenant.as_str());
    assert_eq!(s["tenant"], f.tenant.as_str());
    assert_eq!((s["route"].as_str(), s["tier"].as_str(), s["method"].as_str()), (Some("orders"), Some("standard"), Some("GET")));
    assert_eq!(s["path"], format!("/t/{}/orders/11", f.tenant).as_str(), "the path without its query");
    assert_eq!(s["raw_target"], f.orders("11?expand=lines").as_str());
    let decided = s["decided_by"].as_str().unwrap_or("");
    let shape = decided.split_once('/').and_then(|(layer, rest)| rest.rsplit_once('@').map(|(name, v)| (layer, name, v)));
    assert!(
        matches!(shape, Some((l, n, v)) if ["platform", "tenant", "route"].contains(&l) && !n.is_empty() && v.parse::<u32>().is_ok()),
        "decided_by is <layer>/<bundle>@<version>: {:?}",
        decided
    );

    let r = by_id(&ids[1]);
    assert_eq!((r["status"].as_u64(), r["code"].as_str()), (Some(401), Some("token_required")), "{}", r);
    assert_eq!(r["actor"], Value::Null, "nobody acted");

    let u = by_id(&ids[2]);
    assert_eq!((u["status"].as_u64(), u["code"].as_str()), (Some(503), None), "an upstream's failure carries no gateway code: {}", u);

    let none = f.records(&[local.correlation()]).await;
    assert!(none.is_empty(), "the gateway's own routes leave no access record: {:?}", none);
    f.cleanup().await;
}

async fn generation() -> u64 {
    let r = admin("GET", "/admin/snapshot").await;
    assert_eq!(r.status, 200, "GET /admin/snapshot (GK_ADMIN_TOKEN?): {}", r.text());
    r.json()["generation"].as_u64().expect("a generation")
}

#[tokio::test]
#[ignore]
async fn a_reload_and_a_notification_each_install_a_new_snapshot() {
    let _one = SERIAL.lock().await;
    let before = generation().await;
    let r = admin("POST", "/admin/reload").await;
    assert_eq!(r.status, 200, "{}", r.text());
    let reloaded = r.json()["generation"].as_u64().expect("the new generation");
    assert!(reloaded > before, "{} after {}", reloaded, before);
    assert_eq!(generation().await, reloaded, "the snapshot answered is the one installed");

    let db = gk_core::db::connect().await.expect("a database (PG* settings)");
    db.batch_execute("SELECT pg_notify('gk_config', 'contract-test')").await.expect("notify");
    let mut now = generation().await;
    for _ in 0..50 {
        if now > reloaded {
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
        now = generation().await;
    }
    assert!(now > reloaded, "no rebuild on the gk_config notification ({} stayed {})", now, reloaded);

    let snap = admin("GET", "/admin/snapshot").await.json();
    assert!(snap["routes"].as_u64().unwrap_or(0) > 0, "{}", snap);
    for b in snap["bundles"].as_array().into_iter().flatten() {
        assert!(b["layer"].is_string() && b["name"].is_string() && b["version"].is_number(), "{}", b);
    }
}

#[tokio::test]
#[ignore]
async fn the_admin_listener_takes_nothing_without_its_token() {
    let r = http(&addr("GK_ADMIN_ADDR", "127.0.0.1:9901"), "GET", "/admin/snapshot", &[]).await;
    assert_eq!(r.status, 401);
    assert_eq!(r.json()["error"]["code"], "admin_unauthorized");
    let r = http(&addr("GK_ADMIN_ADDR", "127.0.0.1:9901"), "POST", "/admin/reload", &[("X-GK-Admin-Token", "not-the-token")]).await;
    assert_eq!(r.status, 401);
}
