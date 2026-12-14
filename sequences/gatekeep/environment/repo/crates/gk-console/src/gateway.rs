//! The gateway's admin listener (`127.0.0.1:9901`, header `X-GK-Admin-Token`), as the console uses
//! it: `GET /admin/snapshot` (the generation and each bundle version the running gateway has
//! compiled) and `GET /admin/clock` (business time). The console never reloads the gateway itself:
//! its writes notify (`NOTIFY gk_config`), and the gateway rebuilds on the notification like after a
//! deploy.
//!
//! The admin listener may be down (no gateway running, a rehearsal on other ports): every caller
//! treats `Err` as "not known" and says so, never as a failure of the console's own operation.
use bytes::Bytes;
use http_body_util::{BodyExt, Empty};
use hyper_util::client::legacy::connect::HttpConnector;
use hyper_util::client::legacy::Client;
use hyper_util::rt::TokioExecutor;
use serde::Serialize;
use serde_json::Value;
use std::path::PathBuf;
use std::time::Duration;

/// Where the admin token comes from.
#[derive(Debug, Clone)]
pub enum AdminToken {
    Fixed(String),
    /// Read at every call: `gatectl up` writes a new one each time it starts the gateway.
    File(PathBuf),
    None,
}

impl AdminToken {
    fn value(&self) -> Option<String> {
        match self {
            AdminToken::Fixed(t) => Some(t.clone()),
            AdminToken::File(p) => std::fs::read_to_string(p).ok().map(|t| t.trim().to_string()).filter(|t| !t.is_empty()),
            AdminToken::None => None,
        }
    }
}

pub struct Gateway {
    base: String,
    token: AdminToken,
    timeout: Duration,
    client: Client<HttpConnector, Empty<Bytes>>,
}

/// One bundle as the running gateway reports it. `enforced` is reported by gateways that keep the
/// previous version in force when a new one fails to compile; older gateways leave it out.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct LiveBundle {
    pub layer: String,
    pub name: String,
    pub version: i64,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub enforced: Option<bool>,
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct LiveSnapshot {
    pub generation: i64,
    pub routes: Option<i64>,
    pub bundles: Vec<LiveBundle>,
    pub limiters: Vec<String>,
}

impl LiveSnapshot {
    /// From `GET /admin/snapshot`'s body. Unknown fields are ignored; a field of the wrong type is
    /// left out rather than failing the whole snapshot.
    pub fn from_json(v: &Value) -> Option<LiveSnapshot> {
        let generation = v.get("generation")?.as_i64()?;
        let bundles = v
            .get("bundles")
            .and_then(Value::as_array)
            .map(|list| {
                list.iter()
                    .filter_map(|b| {
                        Some(LiveBundle {
                            layer: b.get("layer")?.as_str()?.to_string(),
                            name: b.get("name")?.as_str()?.to_string(),
                            version: b.get("version")?.as_i64()?,
                            enforced: b.get("enforced").and_then(Value::as_bool),
                        })
                    })
                    .collect()
            })
            .unwrap_or_default();
        let limiters = v
            .get("limiters")
            .and_then(Value::as_array)
            .map(|list| list.iter().filter_map(|l| l.get("name").and_then(Value::as_str).map(str::to_string)).collect())
            .unwrap_or_default();
        Some(LiveSnapshot { generation, routes: v.get("routes").and_then(Value::as_i64), bundles, limiters })
    }

    pub fn bundle(&self, layer: &str, name: &str) -> Option<&LiveBundle> {
        self.bundles.iter().find(|b| b.layer == layer && b.name == name)
    }
}

impl Gateway {
    pub fn new(base: &str, token: AdminToken, timeout: Duration) -> Gateway {
        let mut http = HttpConnector::new();
        http.set_connect_timeout(Some(timeout));
        let client = Client::builder(TokioExecutor::new()).pool_idle_timeout(Duration::from_secs(30)).build(http);
        Gateway { base: base.trim_end_matches('/').to_string(), token, timeout, client }
    }

    pub fn base(&self) -> &str {
        &self.base
    }

    /// `GET <base><path>` with the admin token; the body as JSON.
    pub async fn get_json(&self, path: &str) -> Result<Value, String> {
        let token = self.token.value().ok_or_else(|| "no admin token (GK_ADMIN_TOKEN, or .gatekeep/admin-token from gatectl up)".to_string())?;
        let uri: http::Uri = format!("{}{}", self.base, path).parse().map_err(|e| format!("{}{}: {}", self.base, path, e))?;
        let req = http::Request::builder()
            .method("GET")
            .uri(uri)
            .header("x-gk-admin-token", token)
            .header("accept", "application/json")
            .body(Empty::<Bytes>::new())
            .map_err(|e| e.to_string())?;
        let call = async {
            let resp = self.client.request(req).await.map_err(|e| format!("{}: {}", self.base, e))?;
            let status = resp.status();
            let body = resp.into_body().collect().await.map_err(|e| e.to_string())?.to_bytes();
            if !status.is_success() {
                return Err(format!("{}{} answered {}: {}", self.base, path, status.as_u16(), String::from_utf8_lossy(&body).trim()));
            }
            serde_json::from_slice::<Value>(&body).map_err(|e| format!("{}{}: not JSON: {}", self.base, path, e))
        };
        tokio::time::timeout(self.timeout, call).await.map_err(|_| format!("{} did not answer within {:?}", self.base, self.timeout))?
    }

    pub async fn snapshot(&self) -> Result<LiveSnapshot, String> {
        let v = self.get_json("/admin/snapshot").await?;
        LiveSnapshot::from_json(&v).ok_or_else(|| "the gateway's snapshot has no generation".to_string())
    }

    /// Business time on the running gateway, in Unix seconds.
    pub async fn clock(&self) -> Result<(i64, bool), String> {
        let v = self.get_json("/admin/clock").await?;
        let now = v.get("now").and_then(Value::as_str).ok_or_else(|| "the gateway's clock has no `now`".to_string())?;
        let ms = gk_core::clock::parse_rfc3339(now).ok_or_else(|| format!("the gateway's clock said {}", now))?;
        Ok((ms.div_euclid(1000), v.get("manual").and_then(Value::as_bool).unwrap_or(false)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn reads_a_snapshot_from_before_and_after_enforced() {
        let older = json!({"generation": 4, "routes": 17, "bundles": [{"layer": "route", "name": "orders", "version": 1}],
                           "limiters": [{"name": "tier_rate", "kind": "token_bucket"}]});
        let s = LiveSnapshot::from_json(&older).unwrap();
        assert_eq!(s.generation, 4);
        assert_eq!(s.routes, Some(17));
        assert_eq!(s.bundle("route", "orders").unwrap().enforced, None);
        assert_eq!(s.limiters, vec!["tier_rate".to_string()]);

        let newer = json!({"generation": 9, "bundles": [{"layer": "tenant", "name": "isolation", "version": 5, "enforced": false}]});
        let s = LiveSnapshot::from_json(&newer).unwrap();
        assert_eq!(s.bundle("tenant", "isolation").unwrap().enforced, Some(false));
        assert!(s.bundle("route", "orders").is_none());
    }

    #[test]
    fn a_snapshot_needs_a_generation() {
        assert!(LiveSnapshot::from_json(&json!({"bundles": []})).is_none());
    }

    #[test]
    fn malformed_bundles_are_skipped() {
        let v = json!({"generation": 1, "bundles": [{"layer": "route"}, {"layer": "route", "name": "files", "version": 2}]});
        assert_eq!(LiveSnapshot::from_json(&v).unwrap().bundles.len(), 1);
    }

    #[test]
    fn a_token_file_is_read_at_each_call() {
        let p = std::env::temp_dir().join(format!("gk-console-admin-token-{}", std::process::id()));
        let t = AdminToken::File(p.clone());
        assert_eq!(t.value(), None);
        std::fs::write(&p, "first\n").unwrap();
        assert_eq!(t.value().as_deref(), Some("first"));
        std::fs::write(&p, "second").unwrap();
        assert_eq!(t.value().as_deref(), Some("second"));
        std::fs::remove_file(&p).unwrap();
    }
}
