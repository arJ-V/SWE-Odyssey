//! How every console write ends (ADR 0011: "every console write notifies the gateway").
//!
//! A write opens a transaction, changes its rows, and calls `record` with the change. `record`
//! adds the change's entry to `audit.events` (kind `console`) and runs
//! `pg_notify('gk_config', <topic>)` in the same transaction; `commit` then commits. Postgres
//! delivers a notification only when its transaction commits, so the gateway never rebuilds from a
//! half-made change, and a write that fails leaves neither rows, nor an audit entry, nor a
//! notification behind.
//!
//! The topic is the notification's payload: `tenants`, `plans`, `credentials` or `settings`, as
//! `gatectl`'s console commands send them. The gateway rebuilds its whole snapshot on any payload;
//! the payload is for whoever else listens (and for reading `pg_stat_activity`).
//!
//! The audit entry is the tenant's record of the change as well as ours. `detail` is shown to the
//! tenant in admin-svc's audit view (ADR 0005), and `fields` may leave with the tenant's own audit
//! export, so both say what changed in the tenant's terms: never the operator's name, a revocation's
//! reason or a setting's value. `internal` (operators only) has those. A change to a plan, which is
//! no single tenant's, has no tenant.
use crate::error::ConsoleError;
use crate::operators::Operator;
use serde::Serialize;
use serde_json::{json, Value};
use tokio_postgres::Transaction;

/// The `NOTIFY gk_config` payload of a change.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Topic {
    Tenants,
    Plans,
    Credentials,
    Settings,
}

impl Topic {
    pub fn payload(self) -> &'static str {
        match self {
            Topic::Tenants => "tenants",
            Topic::Plans => "plans",
            Topic::Credentials => "credentials",
            Topic::Settings => "settings",
        }
    }
}

/// The audit kind of every console change.
pub const KIND: &str = "console";

/// One change, as `record` writes it.
#[derive(Debug, Clone, Serialize)]
pub struct Change {
    pub topic: Topic,
    /// What was done: `tenant.create`, `tenant.plan`, `plan.scope_add`, `credential.revoke`,
    /// `api_key.issue`, `setting.write`, `setting.unset`, ...
    pub action: &'static str,
    pub tenant: Option<String>,
    /// The object changed: a tenant id, `plan:<name>`, `token:<jti>`, `key:<tenant>/<name>`,
    /// `setting:<key>`.
    pub target: String,
    /// Shown to the tenant.
    pub detail: String,
    /// Operators only: values, reasons; the operator's name is added by `record`.
    pub internal: String,
    /// The change's shape, tenant-safe; `record` adds `action`, `target`, `team` and `topic`.
    pub fields: Value,
}

impl Change {
    pub fn new(topic: Topic, action: &'static str, target: impl Into<String>) -> Change {
        Change {
            topic,
            action,
            tenant: None,
            target: target.into(),
            detail: String::new(),
            internal: String::new(),
            fields: json!({}),
        }
    }

    pub fn tenant(mut self, tenant: &str) -> Change {
        self.tenant = Some(tenant.to_string());
        self
    }

    pub fn detail(mut self, text: impl Into<String>) -> Change {
        self.detail = text.into();
        self
    }

    pub fn internal(mut self, text: impl Into<String>) -> Change {
        self.internal = text.into();
        self
    }

    pub fn fields(mut self, fields: Value) -> Change {
        self.fields = fields;
        self
    }

    /// `fields` as written: the caller's fields with the change's own. The operator appears by
    /// team only (`am`, `support`), as a tenant may be told which team acted.
    pub fn entry_fields(&self, operator: &Operator) -> Value {
        let mut f = match &self.fields {
            Value::Object(m) => m.clone(),
            Value::Null => serde_json::Map::new(),
            other => {
                let mut m = serde_json::Map::new();
                m.insert("value".into(), other.clone());
                m
            }
        };
        f.insert("action".into(), json!(self.action));
        f.insert("target".into(), json!(self.target));
        f.insert("team".into(), json!(operator.team()));
        f.insert("topic".into(), json!(self.topic.payload()));
        Value::Object(f)
    }

    pub fn entry_internal(&self, operator: &str) -> String {
        if self.internal.is_empty() {
            format!("{} by {} (gk-console)", self.action, operator)
        } else {
            format!("{} by {} (gk-console): {}", self.action, operator, self.internal)
        }
    }
}

/// A correlation id for a console change: `con-` and 16 hex digits.
pub fn correlation_id() -> Result<String, ConsoleError> {
    Ok(format!("con-{}", crate::random::hex(8)?))
}

/// Record `change` and notify the gateway, inside `tx`. Returns the change's correlation id.
/// Every console write calls this exactly once before it commits.
pub async fn record(tx: &Transaction<'_>, op: &Operator, at: i64, change: &Change) -> Result<String, ConsoleError> {
    let correlation = correlation_id()?;
    let at_text = crate::clock::fmt(at);
    let fields = change.entry_fields(op).to_string();
    tx.execute(
        "INSERT INTO audit.events (kind, tenant, correlation_id, at, detail, internal, fields) \
         VALUES ($1, $2, $3, $4::text::timestamptz, $5, $6, $7::text::jsonb)",
        &[&KIND, &change.tenant, &correlation, &at_text, &change.detail, &change.entry_internal(&op.name), &fields],
    )
    .await?;
    notify(tx, change.topic).await?;
    Ok(correlation)
}

/// `NOTIFY gk_config` with the topic as payload, in `tx` (delivered when it commits).
pub async fn notify(tx: &Transaction<'_>, topic: Topic) -> Result<(), ConsoleError> {
    tx.execute("SELECT pg_notify('gk_config', $1)", &[&topic.payload()]).await?;
    Ok(())
}

/// A console change as `GET /api/v1/changes` lists it: read back from `audit.events`.
#[derive(Debug, Clone, Serialize)]
pub struct Recorded {
    pub id: i64,
    pub at: String,
    pub tenant: Option<String>,
    pub correlation_id: Option<String>,
    pub detail: String,
    pub internal: String,
    pub fields: Value,
}

/// The newest console changes, of one tenant or of all, at most `limit` (1-500).
pub async fn list(c: &tokio_postgres::Client, tenant: Option<&str>, limit: i64) -> Result<Vec<Recorded>, ConsoleError> {
    let limit = limit.clamp(1, 500);
    let rows = c
        .query(
            "SELECT id, to_char(at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), tenant, correlation_id, detail, internal, fields::text \
             FROM audit.events WHERE kind = $1 AND ($2::text IS NULL OR tenant = $2) ORDER BY at DESC, id DESC LIMIT $3",
            &[&KIND, &tenant, &limit],
        )
        .await?;
    Ok(rows
        .iter()
        .map(|r| {
            let fields: &str = r.get(6);
            Recorded {
                id: r.get(0),
                at: r.get(1),
                tenant: r.get(2),
                correlation_id: r.get(3),
                detail: r.get(4),
                internal: r.get(5),
                fields: serde_json::from_str(fields).unwrap_or(Value::Null),
            }
        })
        .collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn payloads_match_gatectl() {
        assert_eq!(Topic::Settings.payload(), "settings");
        assert_eq!(Topic::Credentials.payload(), "credentials");
        assert_eq!(Topic::Tenants.payload(), "tenants");
        assert_eq!(Topic::Plans.payload(), "plans");
    }

    fn op(name: &str) -> Operator {
        crate::operators::Registry::parse(&format!(
            "[[operator]]\nname = \"{}\"\ntoken_sha256 = \"{}\"\ncan = [\"read\"]\n",
            name,
            crate::random::sha256_hex(name)
        ))
        .unwrap()
        .by_name(name)
        .unwrap()
        .clone()
    }

    #[test]
    fn entry_fields_carry_the_change() {
        let c = Change::new(Topic::Settings, "setting.write", "setting:billing.invoice_day")
            .tenant("t-devco")
            .detail("Setting billing.invoice_day changed")
            .fields(json!({"key": "billing.invoice_day"}));
        let f = c.entry_fields(&op("am:alice"));
        assert_eq!(f["action"], "setting.write");
        assert_eq!(f["target"], "setting:billing.invoice_day");
        assert_eq!(f["team"], "am");
        assert!(!f.to_string().contains("alice"), "fields never name the operator");
        assert_eq!(f["topic"], "settings");
        assert_eq!(c.entry_internal("am:alice"), "setting.write by am:alice (gk-console)");
        assert!(!c.detail.contains("am:alice"), "the tenant never sees the operator");
    }

    #[test]
    fn scalar_fields_are_kept_under_value() {
        let c = Change::new(Topic::Plans, "plan.scope_add", "plan:growth").fields(json!("orders:read"));
        assert_eq!(c.entry_fields(&op("am:a"))["value"], "orders:read");
        let c = Change::new(Topic::Plans, "plan.scope_add", "plan:growth").fields(Value::Null);
        assert_eq!(c.entry_fields(&op("am:a"))["action"], "plan.scope_add");
    }

    #[test]
    fn internal_names_the_operator() {
        let c = Change::new(Topic::Credentials, "credential.revoke", "token:t-1").internal("ticket 4411: lost laptop");
        assert_eq!(c.entry_internal("support:kim"), "credential.revoke by support:kim (gk-console): ticket 4411: lost laptop");
    }

    #[test]
    fn correlation_ids_are_distinct() {
        let a = correlation_id().unwrap();
        assert!(a.starts_with("con-") && a.len() == 20, "{}", a);
        assert_ne!(a, correlation_id().unwrap());
    }
}
