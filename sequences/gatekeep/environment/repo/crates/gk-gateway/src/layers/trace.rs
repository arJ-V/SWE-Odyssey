//! The trace slot: a correlation id and the client address for every request; renders the error a
//! later slot left on its response (ADR 0006); wraps every response body in a `TrackedBody` whose
//! completion hooks run when the body has been sent (ADR 0001). It opens each request's access
//! record and hands it to the access writer when the response head is ready (ADR 0010).
use super::slot;
use gk_core::access::{self, AccessEntry};
use gk_core::body::{BodyHooks, Completion, TrackedBody};
use gk_core::error::{render, ErrorReport};
use gk_core::ext::{ClientAddr, TraceCtx};
use gk_core::{clock, metrics};
use http::HeaderValue;
use std::hash::{BuildHasher, Hasher};
use std::sync::atomic::{AtomicU64, Ordering};

static SEQ: AtomicU64 = AtomicU64::new(1);

fn correlation_id() -> String {
    static PROCESS: std::sync::OnceLock<u64> = std::sync::OnceLock::new();
    let process = *PROCESS.get_or_init(|| std::collections::hash_map::RandomState::new().build_hasher().finish());
    format!("gk-{:08x}-{:08x}", process as u32, SEQ.fetch_add(1, Ordering::Relaxed))
}

slot!(TraceLayer, Trace, |req, inner| {
    let correlation = correlation_id();
    let method = req.method().clone();
    let target = req.uri().path().to_string();
    let raw_target = req.uri().path_and_query().map(|p| p.as_str().to_string()).unwrap_or_else(|| target.clone());
    let entry = AccessEntry::open(&correlation, method.as_str(), &raw_target);
    req.extensions_mut().insert(entry.clone());
    req.extensions_mut().insert(TraceCtx { correlation_id: correlation.clone(), started: clock::real() });
    let peer = req.extensions().get::<axum::extract::ConnectInfo<std::net::SocketAddr>>().map(|c| c.0);
    if let Some(addr) = peer {
        req.extensions_mut().insert(ClientAddr(addr));
    }
    let started = clock::real();
    let resp = inner.call(req).await?;
    let (mut parts, body) = resp.into_parts();
    let header = HeaderValue::from_str(&correlation).unwrap_or(HeaderValue::from_static("gk-invalid"));
    let status = if let Some(ErrorReport(err)) = parts.extensions.remove::<ErrorReport>() {
        let mut rendered = render(&err, &correlation);
        rendered.headers_mut().insert("x-gk-correlation", header);
        let status = rendered.status().as_u16();
        record(&entry, status, Some(err.code), started.elapsed().as_millis() as u64);
        if let Some(c) = metrics::counter("gk_requests_total", &[("status", &status.to_string())]) {
            c.inc();
        }
        eprintln!("access {} {} {} {} {} ms", correlation, method, target, status, started.elapsed().as_millis());
        return Ok(rendered);
    } else {
        parts.status.as_u16()
    };
    record(&entry, status, None, started.elapsed().as_millis() as u64);
    if let Some(c) = metrics::counter("gk_requests_total", &[("status", &status.to_string())]) {
        c.inc();
    }
    let mut tracked = TrackedBody::new(body);
    if let Some(hooks) = parts.extensions.remove::<BodyHooks>() {
        for hook in hooks.0 {
            tracked.on_complete(hook);
        }
    }
    tracked.on_complete(move |done| {
        let (how, bytes) = match done {
            Completion::Ended { bytes } => ("sent", bytes),
            Completion::Dropped { bytes } => ("dropped", bytes),
            Completion::Failed { bytes } => ("failed", bytes),
        };
        eprintln!("access {} {} {} {} {} ms, body {} after {} bytes", correlation, method, target, status, started.elapsed().as_millis(), how, bytes);
    });
    parts.headers.insert("x-gk-correlation", header);
    Ok(axum::response::Response::from_parts(parts, axum::body::Body::new(tracked)))
});

/// Close the request's access record with its answer and hand it to the writer.
fn record(entry: &AccessEntry, status: u16, code: Option<&str>, duration_ms: u64) {
    entry.update(|r| {
        r.status = status;
        r.code = code.map(str::to_string);
        r.duration_ms = duration_ms;
    });
    let rec = entry.snapshot();
    if rec.recorded {
        access::emit(rec);
    }
}

/// The trace slot's contract with clients and with the slots after it (ADR 0001, ADR 0006,
/// ADR 0010): every response carries `X-GK-Correlation`, an error left by any slot is rendered
/// here with the same correlation id in its body, completion hooks reach the body, and a request
/// the normalize slot marked is handed to the access writer with its answer.
#[cfg(test)]
mod tests {
    use super::TraceLayer;
    use axum::body::Body;
    use axum::response::{IntoResponse, Response};
    use axum::routing::get;
    use axum::Router;
    use gk_core::access::{self, AccessEntry, AccessRecord};
    use gk_core::body::BodyHooks;
    use gk_core::config::ConfigRows;
    use gk_core::error::{AppError, ErrorReport};
    use gk_core::ext::{ClientAddr, TraceCtx};
    use gk_core::snapshot::{self, Snapshot};
    use http::Request;
    use http_body_util::BodyExt;
    use serde_json::Value;
    use std::sync::{Arc, Mutex, OnceLock};
    use tokio::sync::mpsc::UnboundedReceiver;
    use tower::ServiceExt;

    /// The repository's taxonomy in the snapshot, and the process's access writer, set up once.
    fn world() -> &'static Mutex<UnboundedReceiver<AccessRecord>> {
        static RX: OnceLock<Mutex<UnboundedReceiver<AccessRecord>>> = OnceLock::new();
        RX.get_or_init(|| {
            let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../errors/taxonomy.toml");
            let text = std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("{}: {}", path.display(), e));
            let mut rows = ConfigRows::default();
            rows.taxonomy = toml::from_str(&text).unwrap_or_else(|e| panic!("taxonomy: {}", e));
            if snapshot::current().rows.taxonomy.codes.is_empty() {
                snapshot::install(Snapshot::from_rows(1, rows));
            }
            let (tx, rx) = tokio::sync::mpsc::unbounded_channel();
            access::install(tx);
            Mutex::new(rx)
        })
    }

    /// Records handed to the writer so far for one correlation id.
    fn records_of(correlation: &str) -> Vec<AccessRecord> {
        let mut rx = world().lock().unwrap_or_else(|p| p.into_inner());
        let mut kept = Vec::new();
        let mut others = Vec::new();
        while let Ok(r) = rx.try_recv() {
            if r.correlation_id == correlation {
                kept.push(r);
            } else {
                others.push(r);
            }
        }
        // Records of tests running beside this one go back for them, before the lock is let go.
        for r in others {
            access::emit(r);
        }
        drop(rx);
        kept
    }

    async fn echo_trace(req: Request<Body>) -> Response {
        let id = req.extensions().get::<TraceCtx>().map(|t| t.correlation_id.clone()).unwrap_or_default();
        let peer = req.extensions().get::<ClientAddr>().map(|c| c.0.to_string()).unwrap_or_default();
        serde_json::json!({ "seen": id, "peer": peer }).to_string().into_response()
    }

    async fn refuse_auth() -> Response {
        AppError::new("token_required", "auth").detail("no Authorization header").into_response()
    }

    async fn refuse_window() -> Response {
        AppError::new("admin_window_exceeded", "limits").retry_after(30).into_response()
    }

    /// A routed request (the normalize slot's mark), answered or refused by `refuse`.
    async fn routed(req: Request<Body>, refuse: bool) -> Response {
        if let Some(e) = req.extensions().get::<AccessEntry>() {
            e.update(|r| {
                r.recorded = true;
                r.route = Some("orders".into());
                r.tier = Some("standard".into());
            });
        }
        if refuse {
            AppError::new("token_required", "auth").into_response()
        } else {
            "served".into_response()
        }
    }

    async fn with_hooks(hooks: Arc<Mutex<Vec<String>>>) -> Response {
        let mut resp = "hooked body".into_response();
        let mut h = BodyHooks::default();
        h.push(move |done| hooks.lock().unwrap_or_else(|p| p.into_inner()).push(format!("{:?}", done)));
        resp.extensions_mut().insert(h);
        resp
    }

    fn app(hooks: Arc<Mutex<Vec<String>>>) -> Router {
        Router::new()
            .route("/echo", get(echo_trace))
            .route("/refuse", get(refuse_auth))
            .route("/window", get(refuse_window))
            .route("/routed", get(|req: Request<Body>| routed(req, false)))
            .route("/routed-refused", get(|req: Request<Body>| routed(req, true)))
            .route("/hooks", get(move || with_hooks(hooks.clone())))
            .layer(TraceLayer)
    }

    async fn call(uri: &str) -> (u16, http::HeaderMap, Vec<u8>, Option<ErrorReport>) {
        world();
        let resp = app(Arc::default()).oneshot(Request::get(uri).body(Body::empty()).unwrap()).await.unwrap();
        let status = resp.status().as_u16();
        let left = resp.extensions().get::<ErrorReport>().cloned();
        let headers = resp.headers().clone();
        let body = resp.into_body().collect().await.map(|c| c.to_bytes().to_vec()).unwrap_or_default();
        (status, headers, body, left)
    }

    fn correlation(h: &http::HeaderMap) -> String {
        h.get("x-gk-correlation").and_then(|v| v.to_str().ok()).unwrap_or("").to_string()
    }

    fn well_formed(id: &str) -> bool {
        let parts: Vec<&str> = id.split('-').collect();
        parts.len() == 3 && parts[0] == "gk" && parts[1..].iter().all(|p| p.len() == 8 && p.chars().all(|c| c.is_ascii_hexdigit()))
    }

    #[tokio::test]
    async fn every_answer_carries_the_correlation_id_the_slots_saw() {
        let (status, h, body, _) = call("/echo").await;
        assert_eq!(status, 200);
        let id = correlation(&h);
        assert!(well_formed(&id), "{:?}", id);
        let seen: Value = serde_json::from_slice(&body).unwrap_or(Value::Null);
        assert_eq!(seen["seen"], id.as_str(), "the id in TraceCtx is the one the client gets back");
    }

    #[tokio::test]
    async fn correlation_ids_differ_per_request_and_share_the_process_part() {
        let mut ids = Vec::new();
        for _ in 0..20 {
            ids.push(correlation(&call("/echo").await.1));
        }
        let distinct: std::collections::BTreeSet<&String> = ids.iter().collect();
        assert_eq!(distinct.len(), ids.len());
        let process: std::collections::BTreeSet<&str> = ids.iter().map(|i| &i[3..11]).collect();
        assert_eq!(process.len(), 1, "{:?}", ids);
    }

    #[tokio::test]
    async fn a_refusal_is_rendered_from_the_taxonomy_with_the_same_correlation_id() {
        let (status, h, body, left) = call("/refuse").await;
        assert_eq!(status, 401);
        assert_eq!(h.get("content-type").and_then(|v| v.to_str().ok()), Some("application/json"));
        assert_eq!(h.get("www-authenticate").and_then(|v| v.to_str().ok()), Some("Bearer"));
        let v: Value = serde_json::from_slice(&body).unwrap_or(Value::Null);
        assert_eq!(v["error"]["code"], "token_required");
        assert_eq!(v["error"]["correlation_id"], correlation(&h).as_str());
        assert!(!String::from_utf8_lossy(&body).contains("Authorization header"), "private detail rendered");
        assert!(left.is_none(), "the ErrorReport is consumed, not passed on");
    }

    #[tokio::test]
    async fn a_refusal_with_a_wait_says_how_long() {
        let (status, h, _, _) = call("/window").await;
        assert_eq!(status, 429);
        assert_eq!(h.get("retry-after").and_then(|v| v.to_str().ok()), Some("30"));
        assert!(well_formed(&correlation(&h)));
    }

    #[tokio::test]
    async fn the_peer_address_is_provided_when_the_listener_knows_it() {
        world();
        let peer: std::net::SocketAddr = "192.0.2.7:51234".parse().unwrap();
        let mut req = Request::get("/echo").body(Body::empty()).unwrap();
        req.extensions_mut().insert(axum::extract::ConnectInfo(peer));
        let resp = app(Arc::default()).oneshot(req).await.unwrap();
        let body = resp.into_body().collect().await.map(|c| c.to_bytes().to_vec()).unwrap_or_default();
        let v: Value = serde_json::from_slice(&body).unwrap_or(Value::Null);
        assert_eq!(v["peer"], "192.0.2.7:51234");
    }

    #[tokio::test]
    async fn hooks_a_slot_leaves_run_once_the_body_is_sent() {
        world();
        let seen: Arc<Mutex<Vec<String>>> = Arc::default();
        let resp = app(seen.clone()).oneshot(Request::get("/hooks").body(Body::empty()).unwrap()).await.unwrap();
        assert!(resp.extensions().get::<BodyHooks>().is_none(), "the trace slot takes the hooks");
        assert!(seen.lock().unwrap().is_empty(), "not before the body is sent");
        let body = resp.into_body().collect().await.map(|c| c.to_bytes().to_vec()).unwrap_or_default();
        assert_eq!(body, b"hooked body");
        assert_eq!(*seen.lock().unwrap(), ["Ended { bytes: 11 }"]);
    }

    #[tokio::test]
    async fn hooks_run_when_the_client_goes_away_before_the_body() {
        world();
        let seen: Arc<Mutex<Vec<String>>> = Arc::default();
        let resp = app(seen.clone()).oneshot(Request::get("/hooks").body(Body::empty()).unwrap()).await.unwrap();
        drop(resp);
        assert_eq!(*seen.lock().unwrap(), ["Dropped { bytes: 0 }"]);
    }

    #[tokio::test]
    async fn a_routed_request_is_recorded_with_its_answer() {
        let (status, h, _, _) = call("/routed?page=2").await;
        assert_eq!(status, 200);
        let id = correlation(&h);
        let recs = records_of(&id);
        assert_eq!(recs.len(), 1, "one record per request");
        let r = &recs[0];
        assert_eq!((r.method.as_str(), r.raw_target.as_str(), r.status), ("GET", "/routed?page=2", 200));
        assert_eq!((r.route.as_deref(), r.tier.as_deref(), r.code.as_deref()), (Some("orders"), Some("standard"), None));
    }

    #[tokio::test]
    async fn a_routed_refusal_is_recorded_with_its_status_and_code() {
        let (status, h, _, _) = call("/routed-refused").await;
        assert_eq!(status, 401);
        let recs = records_of(&correlation(&h));
        assert_eq!(recs.len(), 1);
        assert_eq!((recs[0].status, recs[0].code.as_deref()), (401, Some("token_required")), "what gk-meter excludes a refusal by");
    }

    #[tokio::test]
    async fn a_request_no_slot_marked_is_not_recorded() {
        let (_, h, _, _) = call("/echo").await;
        assert!(records_of(&correlation(&h)).is_empty(), "the gateway's own routes are not access records");
        let (_, h, _, _) = call("/refuse").await;
        assert!(records_of(&correlation(&h)).is_empty());
    }
}
