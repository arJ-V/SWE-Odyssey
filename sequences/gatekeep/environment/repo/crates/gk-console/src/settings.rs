//! Tenant settings (gk.tenant_settings, migration 0012; ADR 0011): free-form keys that account
//! management, billing and support record for a tenant. Keys are dotted lower-case words
//! (`billing.invoice_day`); values are one line of text. The console does not know what any key
//! means; code that reads a setting owns its meaning, and the console's job is to keep every write
//! to the table on one path.
//!
//! **`write_in` is that path.** Every change to a tenant setting the console makes, from the JSON
//! API or the HTML form, goes through `write_in`: inside one transaction it upserts (or deletes) the
//! row with the operator's name and business time and records the change (`changes::record`: an
//! audit entry and `NOTIFY gk_config` with payload `settings`); `write` opens that transaction and
//! commits it, and anything that ever writes several settings at once calls `write_in` for each in
//! one transaction of its own. A running gateway that
//! reads settings rebuilds its snapshot on that notification, as after a deploy.
use crate::changes::{self, Change, Topic};
use crate::db::{like_prefix, Conn};
use crate::error::ConsoleError;
use crate::model::SettingRow;
use crate::operators::Operator;
use serde::Serialize;
use serde_json::json;
use tokio_postgres::{Client, Transaction};

pub const MAX_KEY_LEN: usize = 96;
pub const MAX_VALUE_LEN: usize = 1024;

/// A key: at least two dotted words of lower-case letters, digits and `_`.
pub fn check_key(key: &str) -> Result<&str, ConsoleError> {
    let word = |s: &str| !s.is_empty() && s.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_');
    if key.len() <= MAX_KEY_LEN && key.contains('.') && key.split('.').all(word) {
        Ok(key)
    } else {
        let shown: String = key.chars().take(100).collect();
        Err(ConsoleError::new("invalid_setting_key").detail(format!("{:?}: keys are dotted lower-case words, like billing.invoice_day", shown)))
    }
}

/// A value: one line of printable text, at most 1024 bytes, without surrounding blanks. An empty
/// value is a value (an explicit "none"); removing a setting is `write` with `None`.
pub fn check_value(value: &str) -> Result<&str, ConsoleError> {
    if value.len() > MAX_VALUE_LEN {
        return Err(ConsoleError::new("invalid_setting_value").detail(format!("{} bytes; at most {}", value.len(), MAX_VALUE_LEN)));
    }
    if value.chars().any(|c| c.is_control()) {
        return Err(ConsoleError::new("invalid_setting_value").detail("control characters (a newline, a tab) are not allowed"));
    }
    if value.trim() != value {
        return Err(ConsoleError::new("invalid_setting_value").detail("leading or trailing blanks"));
    }
    Ok(value)
}

/// The namespace of a key: its first word.
pub fn namespace(key: &str) -> &str {
    key.split('.').next().unwrap_or(key)
}

fn row(r: &tokio_postgres::Row) -> SettingRow {
    SettingRow { tenant: r.get(0), key: r.get(1), value: r.get(2), updated_at: r.get(3), updated_by: r.get(4) }
}

const COLUMNS: &str = "tenant, key, value, updated_at, updated_by";

/// Settings of one tenant, or of every tenant, optionally only keys starting with `prefix`.
pub async fn list(c: &Client, tenant: Option<&str>, prefix: Option<&str>) -> Result<Vec<SettingRow>, ConsoleError> {
    let like = prefix.map(like_prefix);
    let rows = c
        .query(
            &format!(
                "SELECT {} FROM gk.tenant_settings WHERE ($1::text IS NULL OR tenant = $1) \
                 AND ($2::text IS NULL OR key LIKE $2) ORDER BY tenant, key",
                COLUMNS
            ),
            &[&tenant, &like],
        )
        .await?;
    Ok(rows.iter().map(row).collect())
}

pub async fn get(c: &Client, tenant: &str, key: &str) -> Result<Option<SettingRow>, ConsoleError> {
    let r = c
        .query_opt(&format!("SELECT {} FROM gk.tenant_settings WHERE tenant = $1 AND key = $2", COLUMNS), &[&tenant, &key])
        .await?;
    Ok(r.as_ref().map(row))
}

/// How many tenants have each key, for the namespace overview (`GET /api/v1/settings/keys`).
#[derive(Debug, Clone, Serialize)]
pub struct KeyUse {
    pub key: String,
    pub tenants: i64,
    pub last_updated_at: i64,
}

pub async fn key_use(c: &Client, prefix: Option<&str>) -> Result<Vec<KeyUse>, ConsoleError> {
    let like = prefix.map(like_prefix);
    let rows = c
        .query(
            "SELECT key, count(*), max(updated_at) FROM gk.tenant_settings WHERE ($1::text IS NULL OR key LIKE $1) \
             GROUP BY key ORDER BY key",
            &[&like],
        )
        .await?;
    Ok(rows.iter().map(|r| KeyUse { key: r.get(0), tenants: r.get(1), last_updated_at: r.get(2) }).collect())
}

/// What `write` did.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct Written {
    pub tenant: String,
    pub key: String,
    /// The value before, if the setting existed.
    pub previous: Option<String>,
    /// The value now; `None` when the setting was removed.
    pub value: Option<String>,
    pub updated_at: i64,
    pub updated_by: String,
    /// False when nothing changed (the same value written again, or a missing setting removed):
    /// then nothing was recorded and the gateway was not notified.
    pub changed: bool,
    pub correlation_id: Option<String>,
}

/// Set (`Some(value)`) or remove (`None`) one tenant setting, in its own transaction: `write_in`,
/// then commit.
pub async fn write(conn: &mut Conn, op: &Operator, at: i64, tenant: &str, key: &str, value: Option<&str>) -> Result<Written, ConsoleError> {
    let tx = conn.transaction().await?;
    let written = write_in(&tx, op, at, tenant, key, value).await?;
    tx.commit().await?;
    Ok(written)
}

/// Set or remove one tenant setting inside the caller's transaction: the one function through
/// which the console changes `gk.tenant_settings` (module doc). Checks the key, the value, the
/// operator's namespace and the tenant; writes the row with `updated_at = at` (business time) and
/// `updated_by` = the operator's name; records the change and notifies (`settings`, delivered when
/// the caller commits). Writing a setting's current value again changes nothing and records
/// nothing.
pub async fn write_in(tx: &Transaction<'_>, op: &Operator, at: i64, tenant: &str, key: &str, value: Option<&str>) -> Result<Written, ConsoleError> {
    crate::ids::tenant(tenant)?;
    check_key(key)?;
    if let Some(v) = value {
        check_value(v)?;
    }
    op.require_setting(key)?;
    if tx.query_opt("SELECT 1 FROM gk.tenants WHERE id = $1", &[&tenant]).await?.is_none() {
        return Err(ConsoleError::not_found(format!("tenant {}", tenant)));
    }
    let previous: Option<String> = tx
        .query_opt("SELECT value FROM gk.tenant_settings WHERE tenant = $1 AND key = $2 FOR UPDATE", &[&tenant, &key])
        .await?
        .map(|r| r.get(0));
    let changed = previous.as_deref() != value;
    let mut written = Written {
        tenant: tenant.to_string(),
        key: key.to_string(),
        previous: previous.clone(),
        value: value.map(str::to_string),
        updated_at: at,
        updated_by: op.name.clone(),
        changed,
        correlation_id: None,
    };
    if !changed {
        return Ok(written);
    }
    match value {
        Some(v) => {
            tx.execute(
                "INSERT INTO gk.tenant_settings (tenant, key, value, updated_at, updated_by) VALUES ($1, $2, $3, $4, $5) \
                 ON CONFLICT (tenant, key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at, \
                 updated_by = EXCLUDED.updated_by",
                &[&tenant, &key, &v, &at, &op.name],
            )
            .await?;
        }
        None => {
            tx.execute("DELETE FROM gk.tenant_settings WHERE tenant = $1 AND key = $2", &[&tenant, &key]).await?;
        }
    }
    let change = describe(tenant, key, previous.as_deref(), value);
    written.correlation_id = Some(changes::record(tx, op, at, &change).await?);
    Ok(written)
}

/// The audit entry of a settings change. The tenant sees the key and that it changed, not the
/// values: settings can hold contract and billing terms a tenant's own users should not read in an
/// audit view or an audit export. Operators see both values in `internal`.
pub fn describe(tenant: &str, key: &str, previous: Option<&str>, value: Option<&str>) -> Change {
    let (action, detail) = match (previous, value) {
        (None, Some(_)) => ("setting.write", format!("Account setting {} recorded", key)),
        (Some(_), Some(_)) => ("setting.write", format!("Account setting {} changed", key)),
        (_, None) => ("setting.unset", format!("Account setting {} removed", key)),
    };
    Change::new(Topic::Settings, action, format!("setting:{}", key))
        .tenant(tenant)
        .detail(detail)
        .internal(format!("{}: {} -> {}", key, previous.unwrap_or("(none)"), value.unwrap_or("(removed)")))
        .fields(json!({ "key": key, "namespace": namespace(key), "removed": value.is_none() }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keys() {
        for ok in ["billing.invoice_day", "account.owner", "sso.idp.entity_id", "a.b", "x2.y_3"] {
            assert!(check_key(ok).is_ok(), "{}", ok);
        }
        for bad in ["billing", "Billing.day", "billing..day", ".day", "billing.", "billing.invoice-day", "billing.invoice day", ""] {
            assert_eq!(check_key(bad).unwrap_err().code, "invalid_setting_key", "{}", bad);
        }
        assert!(check_key(&format!("a.{}", "b".repeat(MAX_KEY_LEN))).is_err());
    }

    #[test]
    fn values() {
        assert!(check_value("15").is_ok());
        assert!(check_value("").is_ok());
        assert!(check_value("PO 2026/Q1 – net 30").is_ok());
        assert!(check_value("two\nlines").is_err());
        assert!(check_value("tab\there").is_err());
        assert!(check_value(" padded").is_err());
        assert!(check_value(&"x".repeat(MAX_VALUE_LEN + 1)).is_err());
    }

    #[test]
    fn namespaces() {
        assert_eq!(namespace("billing.invoice_day"), "billing");
        assert_eq!(namespace("sso.idp.entity_id"), "sso");
    }

    #[test]
    fn descriptions_never_show_values_to_the_tenant() {
        let c = describe("t-devco", "billing.invoice_day", Some("1"), Some("15"));
        assert_eq!(c.action, "setting.write");
        assert_eq!(c.topic, Topic::Settings);
        assert_eq!(c.detail, "Account setting billing.invoice_day changed");
        assert!(!c.detail.contains("15"));
        assert_eq!(c.internal, "billing.invoice_day: 1 -> 15");
        assert!(!c.fields.to_string().contains("15"), "values stay out of fields");
        assert_eq!(describe("t-devco", "billing.invoice_day", None, Some("1")).detail, "Account setting billing.invoice_day recorded");
        let gone = describe("t-devco", "billing.invoice_day", Some("1"), None);
        assert_eq!(gone.action, "setting.unset");
        assert_eq!(gone.fields["removed"], true);
        assert_eq!(gone.internal, "billing.invoice_day: 1 -> (removed)");
    }
}
