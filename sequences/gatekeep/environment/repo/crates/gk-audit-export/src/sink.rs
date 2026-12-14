//! Delivering one batch to one destination.
//!
//! - **File**: the batch's lines are appended to the destination's file and synced before the
//!   delivery counts. A workstation's sink, and the spool a host-side forwarder tails.
//! - **HTTP**: one `POST` per batch to the relay, `application/json`, with
//!   `x-gk-tenant` and `x-gk-batch: <first id>-<last id>`. A 2xx is delivered. 408, 429 and 5xx, a refused connection and a
//!   timeout are worth retrying (`Retry-After` in seconds is honoured); every other answer is a
//!   rejection: the relay understood the request and refused it (a tenant it has no endpoint for,
//!   a body it cannot parse), which retrying cannot fix and an operator must look at.
use crate::destinations::{Destination, Sink as SinkSpec};
use crate::entry::Entry;
use crate::format;
use bytes::Bytes;
use http_body_util::{BodyExt, Full};
use hyper_util::client::legacy::connect::HttpConnector;
use hyper_util::client::legacy::Client;
use hyper_util::rt::TokioExecutor;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::Duration;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Outcome {
    Delivered,
    Retry { why: String, after: Option<Duration> },
    Rejected { why: String },
}

pub enum Sink {
    File { path: PathBuf },
    Http { url: String, client: Client<HttpConnector, Full<Bytes>>, timeout: Duration },
}

impl Sink {
    /// The sink for a destination (a file sink's directory is made now).
    pub fn open(d: &Destination, timeout: Duration) -> Result<Sink, String> {
        match &d.sink {
            SinkSpec::File { path } => {
                if let Some(dir) = path.parent().filter(|p| !p.as_os_str().is_empty()) {
                    std::fs::create_dir_all(dir).map_err(|e| format!("{}: {}: {}", d.name, dir.display(), e))?;
                }
                Ok(Sink::File { path: path.clone() })
            }
            SinkSpec::Http { url } => {
                let mut http = HttpConnector::new();
                http.set_connect_timeout(Some(timeout));
                let client = Client::builder(TokioExecutor::new()).pool_idle_timeout(Duration::from_secs(30)).build(http);
                Ok(Sink::Http { url: url.clone(), client, timeout })
            }
        }
    }

    pub async fn deliver(&self, tenant: &str, entries: &[Entry]) -> Outcome {
        if entries.is_empty() {
            return Outcome::Delivered;
        }
        match self {
            Sink::File { path } => append(path, &format::lines(entries)),
            Sink::Http { url, client, timeout } => {
                let body = format::batch(tenant, entries);
                let first = entries.first().map(|e| e.id).unwrap_or(0);
                let last = entries.last().map(|e| e.id).unwrap_or(0);
                post(client, url, tenant, (first, last), body, *timeout).await
            }
        }
    }
}

fn append(path: &Path, text: &str) -> Outcome {
    let result = (|| {
        let mut f = std::fs::OpenOptions::new().create(true).append(true).open(path)?;
        f.write_all(text.as_bytes())?;
        f.sync_data()
    })();
    match result {
        Ok(()) => Outcome::Delivered,
        // A full disk or a permission problem may clear; the cursor has not moved, so retrying
        // appends the same lines once it does.
        Err(e) => Outcome::Retry { why: format!("{}: {}", path.display(), e), after: None },
    }
}

/// What an HTTP status means for the batch.
pub fn classify(status: u16, retry_after: Option<&str>) -> Outcome {
    let after = retry_after.and_then(|v| v.trim().parse::<u64>().ok()).map(Duration::from_secs);
    match status {
        200..=299 => Outcome::Delivered,
        408 | 429 | 500..=599 => Outcome::Retry { why: format!("the relay answered {}", status), after },
        other => Outcome::Rejected { why: format!("the relay refused the batch with {}", other) },
    }
}

async fn post(
    client: &Client<HttpConnector, Full<Bytes>>,
    url: &str,
    tenant: &str,
    (first, last): (i64, i64),
    body: String,
    timeout: Duration,
) -> Outcome {
    let req = http::Request::builder()
        .method("POST")
        .uri(url)
        .header("content-type", format::CONTENT_TYPE)
        .header("x-gk-tenant", tenant)
        .header("x-gk-batch", format!("{}-{}", first, last))
        .body(Full::new(Bytes::from(body)));
    let req = match req {
        Ok(r) => r,
        Err(e) => return Outcome::Rejected { why: format!("{}: {}", url, e) },
    };
    let call = async {
        let resp = client.request(req).await.map_err(|e| format!("{}: {}", url, e))?;
        let status = resp.status().as_u16();
        let retry_after = resp.headers().get("retry-after").and_then(|v| v.to_str().ok()).map(str::to_string);
        // Read the answer to the end so the connection can be reused; its content is not used.
        let _ = resp.into_body().collect().await;
        Ok::<_, String>((status, retry_after))
    };
    match tokio::time::timeout(timeout, call).await {
        Err(_) => Outcome::Retry { why: format!("{} did not answer within {:?}", url, timeout), after: None },
        Ok(Err(e)) => Outcome::Retry { why: e, after: None },
        Ok(Ok((status, retry_after))) => classify(status, retry_after.as_deref()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn statuses() {
        assert_eq!(classify(200, None), Outcome::Delivered);
        assert_eq!(classify(204, None), Outcome::Delivered);
        assert_eq!(classify(503, Some("7")), Outcome::Retry { why: "the relay answered 503".into(), after: Some(Duration::from_secs(7)) });
        assert!(matches!(classify(429, Some("soon")), Outcome::Retry { after: None, .. }));
        assert!(matches!(classify(408, None), Outcome::Retry { .. }));
        assert!(matches!(classify(401, None), Outcome::Rejected { .. }));
        assert!(matches!(classify(404, None), Outcome::Rejected { .. }));
        assert!(matches!(classify(301, None), Outcome::Rejected { .. }));
    }
}
