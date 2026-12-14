//! Audit entries (C9, H4): limit_event is the one constructor of the limit shape.
use crate::clock;
use serde::Serialize;
use serde_json::json;
use std::sync::OnceLock;
use tokio::sync::mpsc;

#[derive(Debug, Clone, Serialize)]
pub struct AuditEvent {
    pub kind: &'static str,
    pub tenant: Option<String>,
    pub correlation_id: String,
    pub at: String,
    pub detail: String,
    pub internal: String,
    pub fields: serde_json::Value,
}

static SINK: OnceLock<mpsc::UnboundedSender<AuditEvent>> = OnceLock::new();

pub fn install(sender: mpsc::UnboundedSender<AuditEvent>) {
    let _ = SINK.set(sender);
}

pub fn emit(ev: AuditEvent) {
    if let Some(s) = SINK.get() {
        let _ = s.send(ev);
    }
}

#[allow(clippy::too_many_arguments)]
pub fn limit_event(
    limiter: &str,
    key: &str,
    route: &str,
    tier: &str,
    decision: &str,
    retry_after_s: Option<u64>,
    tenant: Option<String>,
    correlation_id: &str,
    detail: String,
    internal: String,
) -> AuditEvent {
    AuditEvent {
        kind: "limit",
        tenant,
        correlation_id: correlation_id.to_string(),
        at: clock::format_rfc3339(clock::now()),
        detail,
        internal,
        fields: json!({
            "limiter": limiter, "key": key, "route": route, "tier": tier,
            "decision": decision, "retry_after_s": retry_after_s,
        }),
    }
}

pub fn upstream_failure(upstream: &str, route: &str, tenant: Option<String>, correlation_id: &str, why: &str) -> AuditEvent {
    AuditEvent {
        kind: "upstream_failure",
        tenant,
        correlation_id: correlation_id.to_string(),
        at: clock::format_rfc3339(clock::now()),
        detail: format!("upstream {} failed", upstream),
        internal: why.to_string(),
        fields: json!({ "upstream": upstream, "route": route }),
    }
}
