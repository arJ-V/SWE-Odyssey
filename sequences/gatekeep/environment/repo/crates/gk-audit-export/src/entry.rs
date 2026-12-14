//! The shipped shape of an audit entry. It is the tenant's view of the entry (what admin-svc's
//! audit view shows, plus the entry's `fields`), and nothing else: there is deliberately no
//! `internal` here, so no code path of the export can put it on the wire.
use serde::Serialize;
use serde_json::Value;

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Entry {
    /// `audit.events.id`: the order of delivery, and what receivers deduplicate on.
    pub id: i64,
    pub kind: String,
    pub tenant: String,
    /// Business time (ADR 0007), RFC 3339 in UTC.
    pub at: String,
    pub correlation_id: String,
    pub detail: String,
    /// The entry's shape (ADR 0005: the limit shape's `limiter`, `key`, `route`, `tier`,
    /// `decision`, `retry_after_s`; a console change's `action`, `target`, ...). An object.
    pub fields: Value,
}

impl Entry {
    /// From the columns as `source` selects them; `fields` arrives as JSON text.
    pub fn from_columns(id: i64, kind: String, tenant: String, at: String, correlation_id: String, detail: String, fields: &str) -> Entry {
        let fields = match serde_json::from_str::<Value>(fields) {
            Ok(v @ Value::Object(_)) => v,
            // `fields` is jsonb NOT NULL DEFAULT '{}'; anything but an object is shipped as found,
            // under a key that says so, rather than dropped.
            Ok(other) => serde_json::json!({ "value": other }),
            Err(_) => serde_json::json!({}),
        };
        Entry { id, kind, tenant, at, correlation_id, detail, fields }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_serialized_entry_has_exactly_the_tenant_fields() {
        let e = Entry::from_columns(
            7,
            "limit".into(),
            "t-acme".into(),
            "2026-02-24T10:00:00Z".into(),
            "gk-1".into(),
            "too many requests".into(),
            r#"{"limiter":"admin_window","tier":"admin"}"#,
        );
        let v = serde_json::to_value(&e).unwrap();
        let mut keys: Vec<&str> = v.as_object().unwrap().keys().map(String::as_str).collect();
        keys.sort();
        assert_eq!(keys, vec!["at", "correlation_id", "detail", "fields", "id", "kind", "tenant"]);
        assert_eq!(v["fields"]["limiter"], "admin_window");
    }

    #[test]
    fn fields_that_are_not_an_object_are_kept_under_value() {
        let e = Entry::from_columns(1, "k".into(), "t".into(), "x".into(), "".into(), "".into(), "[1,2]");
        assert_eq!(e.fields, serde_json::json!({"value": [1, 2]}));
        let e = Entry::from_columns(1, "k".into(), "t".into(), "x".into(), "".into(), "".into(), "not json");
        assert_eq!(e.fields, serde_json::json!({}));
    }
}
