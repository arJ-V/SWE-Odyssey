//! Imitations of the six upstreams on 127.0.0.1:9001-9006, for development only. Each logs one
//! JSON line per request it receives (what graders read from the frozen fleet).
use axum::body::{Body, Bytes};
use axum::extract::{Path, Query, State};
use axum::http::{HeaderMap, Method, StatusCode, Uri};
use axum::response::{IntoResponse, Response};
use axum::routing::{any, get};
use axum::{Json, Router};
use futures_util::stream;
use serde_json::json;
use std::collections::HashMap;
use std::sync::Arc;
use std::time::Duration;
use tokio_postgres::NoTls;

#[derive(Clone)]
struct Svc {
    name: &'static str,
}

fn log(svc: &Svc, method: &Method, uri: &Uri, headers: &HeaderMap) {
    let h = |k: &str| headers.get(k).and_then(|v| v.to_str().ok()).unwrap_or("").to_string();
    println!(
        "{}",
        json!({"svc": svc.name, "method": method.as_str(), "uri": uri.to_string(),
               "tenant": h("x-gk-tenant"), "principal": h("x-gk-principal"), "correlation": h("x-gk-correlation")})
    );
}

async fn echo(State(svc): State<Arc<Svc>>, method: Method, uri: Uri, headers: HeaderMap, body: Bytes) -> Response {
    log(&svc, &method, &uri, &headers);
    let q: HashMap<String, String> = uri.query().unwrap_or("").split('&').filter_map(|p| p.split_once('=')).map(|(a, b)| (a.to_string(), b.to_string())).collect();
    if let Some(s) = q.get("status").and_then(|s| s.parse::<u16>().ok()) {
        return StatusCode::from_u16(s).unwrap_or(StatusCode::OK).into_response();
    }
    if let Some(ms) = q.get("delay_ms").and_then(|s| s.parse::<u64>().ok()) {
        tokio::time::sleep(Duration::from_millis(ms)).await;
    }
    if let Some(n) = q.get("stream_chunks").and_then(|s| s.parse::<usize>().ok()) {
        let chunks = stream::unfold(0usize, move |i| async move {
            if i >= n {
                return None;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
            Some((Ok::<_, std::io::Error>(Bytes::from(format!("chunk {}\n", i))), i + 1))
        });
        return Response::new(Body::from_stream(chunks));
    }
    Json(json!({"svc": svc.name, "path": uri.path(), "query": uri.query(), "bytes": body.len(),
                "tenant": headers.get("x-gk-tenant").and_then(|v| v.to_str().ok())}))
    .into_response()
}

/// reports-svc: the tenant comes from the `tenant` query parameter; 400 without it.
async fn reports(State(svc): State<Arc<Svc>>, method: Method, uri: Uri, headers: HeaderMap, Query(q): Query<HashMap<String, String>>) -> Response {
    log(&svc, &method, &uri, &headers);
    match q.get("tenant") {
        None => (StatusCode::BAD_REQUEST, Json(json!({"error": "tenant required"}))).into_response(),
        Some(t) => Json(json!({"report": uri.path(), "tenant": t})).into_response(),
    }
}

/// admin-svc: the tenant's audit view, from audit.events, showing `detail` and never `internal`.
async fn audit_view(State(svc): State<Arc<Svc>>, Path(tenant): Path<String>, method: Method, uri: Uri, headers: HeaderMap) -> Response {
    log(&svc, &method, &uri, &headers);
    let dsn = std::env::var("GK_AUDIT_DATABASE_URL").unwrap_or_else(|_| "host=127.0.0.1 user=builder dbname=gatekeep".into());
    let Ok((client, conn)) = tokio_postgres::connect(&dsn, NoTls).await else {
        return StatusCode::SERVICE_UNAVAILABLE.into_response();
    };
    tokio::spawn(conn);
    let rows = match client
        .query("SELECT to_char(at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), kind, correlation_id, detail FROM audit.events WHERE tenant = $1 ORDER BY at DESC, correlation_id LIMIT 500", &[&tenant])
        .await
    {
        Ok(r) => r,
        Err(_) => return StatusCode::SERVICE_UNAVAILABLE.into_response(),
    };
    let entries: Vec<_> = rows
        .iter()
        .map(|r| json!({"at": r.get::<_, String>(0), "kind": r.get::<_, String>(1), "correlation_id": r.get::<_, String>(2), "detail": r.get::<_, String>(3)}))
        .collect();
    Json(json!({"tenant": tenant, "entries": entries})).into_response()
}

fn app(name: &'static str) -> Router {
    let svc = Arc::new(Svc { name });
    let r = Router::new();
    let r = match name {
        "admin-svc" => r.route("/t/{tenant}/admin/audit", get(audit_view)),
        "reports-svc" => r.route("/legacy/reports/{*rest}", any(reports)).route("/legacy/export/{*rest}", any(reports)),
        _ => r,
    };
    r.fallback(echo).with_state(svc)
}

#[tokio::main]
async fn main() {
    let names = ["orders-svc", "ledger-svc", "files-svc", "admin-svc", "reports-svc", "sync-svc"];
    let mut tasks = Vec::new();
    for (i, name) in names.iter().enumerate() {
        let port = 9001 + i as u16;
        let Ok(l) = tokio::net::TcpListener::bind(("127.0.0.1", port)).await else {
            eprintln!("cannot bind {}", port);
            return;
        };
        let a = app(name);
        tasks.push(tokio::spawn(async move { axum::serve(l, a).await }));
    }
    for t in tasks {
        let _ = t.await;
    }
}
