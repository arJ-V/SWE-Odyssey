//! Access records (ADR 0010): one row of `audit.access` per request the proxy listener routes,
//! written by the gateway's access writer in batches (every 200 ms of real time, like audit
//! entries). The trace slot opens the record (`AccessEntry`) and closes it with the answer's status
//! and error code; the slots in between add what they decided: the canonical path and the route
//! (normalize), who acted (auth) and which policy bundle decided (policy).
//!
//! A record names the deciding layer and bundle with its version (`decided_by`,
//! `route/orders@1`), never the rule: rules are read from the bundle's source
//! (`gatectl policy show`).
use crate::clock;
use std::sync::{Arc, Mutex, OnceLock};
use tokio::sync::mpsc;

#[derive(Debug, Clone, Default, serde::Serialize)]
pub struct AccessRecord {
    /// Business time the request arrived (RFC 3339).
    pub at: String,
    pub correlation_id: String,
    pub method: String,
    /// The request target as the client sent it, query included.
    pub raw_target: String,
    /// The canonical path the slots decided on; empty when the request was refused before routing.
    pub path: Option<String>,
    pub route: Option<String>,
    pub tier: Option<String>,
    /// The tenant whose data the request is about (ADR 0002, the resource tenant).
    pub tenant: Option<String>,
    /// The credential's identity, as upstreams see it in `X-GK-Principal`.
    pub actor: Option<String>,
    /// The credential's own tenant.
    pub actor_tenant: Option<String>,
    pub status: u16,
    /// The error code of a refused request (ADR 0006).
    pub code: Option<String>,
    /// `<layer>/<bundle>@<version>` of the policy decision, when policy decided.
    pub decided_by: Option<String>,
    /// Real time from arrival to the response head, in milliseconds.
    pub duration_ms: u64,
    /// Set by the normalize slot for every request of the proxy listener but the gateway's own
    /// routes (`/healthz`, the child endpoint); only these are recorded.
    #[serde(skip)]
    pub recorded: bool,
}

/// The record of the request in flight. Provided by the trace slot; the slots that fill a part of
/// it require it (gateway/stack.toml).
#[derive(Debug, Clone, Default)]
pub struct AccessEntry(pub Arc<Mutex<AccessRecord>>);

impl AccessEntry {
    pub fn open(correlation_id: &str, method: &str, raw_target: &str) -> AccessEntry {
        let rec = AccessRecord {
            at: clock::format_rfc3339(clock::now()),
            correlation_id: correlation_id.to_string(),
            method: method.to_string(),
            raw_target: raw_target.to_string(),
            ..AccessRecord::default()
        };
        AccessEntry(Arc::new(Mutex::new(rec)))
    }

    /// Change the record in place (a poisoned lock is taken over: a record is never worth a panic).
    pub fn update(&self, f: impl FnOnce(&mut AccessRecord)) {
        let mut guard = match self.0.lock() {
            Ok(g) => g,
            Err(poisoned) => poisoned.into_inner(),
        };
        f(&mut guard);
    }

    pub fn snapshot(&self) -> AccessRecord {
        match self.0.lock() {
            Ok(g) => g.clone(),
            Err(poisoned) => poisoned.into_inner().clone(),
        }
    }
}

static SINK: OnceLock<mpsc::UnboundedSender<AccessRecord>> = OnceLock::new();

pub fn install(sender: mpsc::UnboundedSender<AccessRecord>) {
    let _ = SINK.set(sender);
}

/// Hand a finished record to the access writer.
pub fn emit(rec: AccessRecord) {
    if let Some(s) = SINK.get() {
        let _ = s.send(rec);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn slots_fill_one_record() {
        let e = AccessEntry::open("gk-1", "GET", "/t/t-a/orders/%41");
        let seen_by_policy = e.clone();
        e.update(|r| {
            r.path = Some("/t/t-a/orders/A".into());
            r.route = Some("orders".into());
        });
        seen_by_policy.update(|r| r.decided_by = Some("route/orders@1".into()));
        let r = e.snapshot();
        assert_eq!(r.raw_target, "/t/t-a/orders/%41");
        assert_eq!(r.path.as_deref(), Some("/t/t-a/orders/A"));
        assert_eq!(r.decided_by.as_deref(), Some("route/orders@1"));
    }
}
