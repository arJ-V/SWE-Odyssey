//! The admin listener's observability against a running gateway and its database (`bin/gatectl
//! up`, the PG* settings): every series `GET /admin/metrics` exposes is declared in the repository's
//! gateway/metrics.toml, and `GET /admin/explain` replays recent access records with a trace that
//! agrees with the engine. Slow and reads the database, so `#[ignore]`d:
//! `cargo test -p gatekeep -- --ignored` (runbook release.md). The admin listener is found at
//! `GK_ADMIN_ADDR` (default 127.0.0.1:9901) with `GK_ADMIN_TOKEN`.
use gk_core::metrics::catalog::Catalog;
use gk_core::metrics::scrape::Scrape;
use serde_json::Value;
use tokio::io::{AsyncReadExt, AsyncWriteExt};

fn admin_addr() -> String {
    std::env::var("GK_ADMIN_ADDR").unwrap_or_else(|_| "127.0.0.1:9901".into())
}

/// One GET on the admin listener: status and body (`Connection: close`, no chunking expected for
/// these small answers, but handled).
async fn get(path: &str) -> (u16, String) {
    get_as(path, &std::env::var("GK_ADMIN_TOKEN").unwrap_or_default()).await
}

async fn get_as(path: &str, token: &str) -> (u16, String) {
    let mut s = tokio::net::TcpStream::connect(admin_addr()).await.unwrap_or_else(|e| panic!("the gateway's admin listener (bin/gatectl up): {}", e));
    let req = format!("GET {} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\nX-GK-Admin-Token: {}\r\n\r\n", path, token);
    s.write_all(req.as_bytes()).await.unwrap_or_else(|e| panic!("write: {}", e));
    let mut raw = Vec::new();
    s.read_to_end(&mut raw).await.unwrap_or_else(|e| panic!("read: {}", e));
    let text = String::from_utf8_lossy(&raw).into_owned();
    let (head, body) = text.split_once("\r\n\r\n").unwrap_or((&text, ""));
    let status = head.split_whitespace().nth(1).and_then(|s| s.parse().ok()).unwrap_or(0);
    let body = if head.to_ascii_lowercase().contains("transfer-encoding: chunked") { unchunk(body) } else { body.to_string() };
    (status, body)
}

fn unchunk(mut raw: &str) -> String {
    let mut out = String::new();
    while let Some((size, rest)) = raw.split_once("\r\n") {
        let Ok(n) = usize::from_str_radix(size.trim(), 16) else { break };
        if n == 0 || rest.len() < n {
            break;
        }
        out.push_str(&rest[..n]);
        raw = rest[n..].trim_start_matches("\r\n");
    }
    out
}

async fn db() -> tokio_postgres::Client {
    gk_core::db::connect().await.unwrap_or_else(|e| panic!("the database (PG* settings): {}", e))
}

fn repo_catalog() -> Catalog {
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../gateway/metrics.toml");
    let text = std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("{}: {}", path.display(), e));
    Catalog::parse(&text).unwrap_or_else(|e| panic!("{}", e))
}

#[tokio::test]
#[ignore]
async fn the_gateway_exposes_only_declared_series() {
    let (status, body) = get("/admin/metrics").await;
    assert_eq!(status, 200, "{}", body);
    let scrape = Scrape::parse(&body).unwrap_or_else(|e| panic!("{}", e));
    assert!(scrape.types.contains_key("gk_requests_total"), "{}", body);
    let undeclared = scrape.undeclared(&repo_catalog());
    assert!(undeclared.is_empty(), "the gateway exposes series the repository does not declare (deploy --component config?):\n{}", undeclared.join("\n"));
}

#[tokio::test]
#[ignore]
async fn replays_of_recent_records_agree_with_the_engine() {
    let client = db().await;
    let rows = client
        .query(
            "SELECT correlation_id FROM audit.access WHERE path IS NOT NULL AND (actor LIKE 'key:%' OR actor LIKE 'token:%') \
             ORDER BY id DESC LIMIT 25",
            &[],
        )
        .await
        .unwrap_or_else(|e| panic!("{}", e));
    if rows.is_empty() {
        eprintln!("no access records with an actor: nothing to replay");
        return;
    }
    let mut replayed = 0;
    for r in &rows {
        let id: String = r.get(0);
        let (status, body) = get(&format!("/admin/explain?correlation_id={}", id)).await;
        let x: Value = serde_json::from_str(&body).unwrap_or(Value::Null);
        if status == 400 {
            // A key revoked since, or a child token: explain says why and that is all it can do.
            let detail = x["error"]["detail"].as_str().unwrap_or("");
            assert!(detail.contains("no API key") || detail.contains("no root token"), "{}: {}", id, body);
            continue;
        }
        assert_eq!(status, 200, "{}: {}", id, body);
        assert_eq!(x["recorded"]["correlation_id"], Value::from(id.clone()), "{}", body);
        assert_ne!(x["trace_agrees"], Value::Bool(false), "{}: the trace disagrees with the engine: {}", id, body);
        let steps: Vec<&str> = x["steps"].as_array().map(|a| a.iter().filter_map(|s| s["slot"].as_str()).collect()).unwrap_or_default();
        assert_eq!(steps.first(), Some(&"normalize"), "{}", body);
        replayed += 1;
    }
    assert!(replayed > 0, "every record was unexplainable");
}

#[tokio::test]
#[ignore]
async fn explain_refuses_what_it_cannot_take() {
    for (q, want) in [
        ("/admin/explain?path=/t/x/orders", "name the credential"),
        ("/admin/explain?path=orders&kind=token&tenant=t", "canonical path"),
        ("/admin/explain?correlation_id=x&path=/a", "correlation_id alone"),
        ("/admin/explain?path=/a&actor=basic:someone", "token:<jti> or key:<tenant>/<name>"),
    ] {
        let (status, body) = get(q).await;
        assert_eq!(status, 400, "{}: {}", q, body);
        assert!(body.contains(want), "{}: {}", q, body);
    }
    let (status, _) = get_as("/admin/explain?path=/a&kind=key&tenant=t", "not-the-admin-token").await;
    assert_eq!(status, 401);
}
