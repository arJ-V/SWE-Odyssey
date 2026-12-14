//! Tenants (gk.tenants) and what the console shows about each: its plan and the scopes the plan
//! grants, its token keys, how many credentials it holds and its settings.
//!
//! Writes: creating a tenant (with its first token key, so it can be issued tokens), renaming it,
//! moving it to another plan. A plan change takes effect for credentials issued afterwards: a root
//! token's scopes are fixed when it is issued (ADR 0002), so tokens already issued keep theirs until
//! they expire or are revoked; the change's response says how many that is.
use crate::changes::{self, Change, Topic};
use crate::db::Conn;
use crate::error::ConsoleError;
use crate::model::{KeyState, TenantRow, TenantSummary, TokenKeyRow};
use crate::operators::Operator;
use serde::{Deserialize, Serialize};
use serde_json::json;
use tokio_postgres::Client;

#[derive(Debug, Clone, Default, Deserialize)]
pub struct ListFilter {
    /// Only tenants on this plan.
    pub plan: Option<String>,
    /// Only tenants whose id or name contains this (case-insensitive).
    pub q: Option<String>,
}

pub async fn list(c: &Client, f: &ListFilter) -> Result<Vec<TenantSummary>, ConsoleError> {
    if let Some(p) = &f.plan {
        crate::ids::plan(p)?;
    }
    let q = f.q.as_deref().map(str::trim).filter(|q| !q.is_empty()).map(|q| format!("%{}%", q.to_lowercase().replace('\\', "\\\\").replace('%', "\\%").replace('_', "\\_")));
    let rows = c
        .query(
            "SELECT t.id, t.name, t.plan, \
               (SELECT count(*) FROM gk.tokens k WHERE k.tenant = t.id AND NOT k.revoked), \
               (SELECT count(*) FROM gk.api_keys a WHERE a.tenant = t.id AND NOT a.revoked), \
               (SELECT count(*) FROM gk.tenant_settings s WHERE s.tenant = t.id) \
             FROM gk.tenants t \
             WHERE ($1::text IS NULL OR t.plan = $1) AND ($2::text IS NULL OR lower(t.id) LIKE $2 OR lower(t.name) LIKE $2) \
             ORDER BY t.id",
            &[&f.plan, &q],
        )
        .await?;
    Ok(rows
        .iter()
        .map(|r| TenantSummary {
            tenant: TenantRow { id: r.get(0), name: r.get(1), plan: r.get(2) },
            live_tokens: r.get(3),
            live_api_keys: r.get(4),
            settings: r.get(5),
        })
        .collect())
}

pub async fn get(c: &Client, id: &str) -> Result<TenantRow, ConsoleError> {
    crate::ids::tenant(id)?;
    let r = c
        .query_opt("SELECT id, name, plan FROM gk.tenants WHERE id = $1", &[&id])
        .await?
        .ok_or_else(|| ConsoleError::not_found(format!("tenant {}", id)))?;
    Ok(TenantRow { id: r.get(0), name: r.get(1), plan: r.get(2) })
}

pub async fn token_keys(c: &Client, tenant: &str) -> Result<Vec<TokenKeyRow>, ConsoleError> {
    let rows = c
        .query("SELECT kid, active, retired FROM gk.token_keys WHERE tenant = $1 ORDER BY active DESC, retired, kid DESC", &[&tenant])
        .await?;
    Ok(rows.iter().map(|r| TokenKeyRow { kid: r.get(0), state: KeyState::of(r.get(1), r.get(2)) }).collect())
}

/// Everything the tenant page shows.
#[derive(Debug, Clone, Serialize)]
pub struct TenantDetail {
    #[serde(flatten)]
    pub tenant: TenantRow,
    pub plan_scopes: Vec<String>,
    pub token_keys: Vec<TokenKeyRow>,
    pub tokens: Counts,
    pub api_keys: Counts,
    /// Children recorded by the child endpoint; `None` when the database has no such table.
    pub children: Option<Counts>,
    /// Legacy Basic logins; `None` when the database has no such table.
    pub basic_logins: Option<i64>,
    pub settings: i64,
}

#[derive(Debug, Clone, Copy, Default, Serialize, PartialEq, Eq)]
pub struct Counts {
    pub live: i64,
    pub revoked: i64,
}

pub async fn detail(c: &Client, id: &str) -> Result<TenantDetail, ConsoleError> {
    let tenant = get(c, id).await?;
    let plan_scopes = crate::plans::scopes_of(c, &tenant.plan).await?;
    let token_keys = token_keys(c, id).await?;
    let counts = move |sql: &'static str| async move {
        let r = c.query_one(sql, &[&id]).await?;
        Ok::<Counts, ConsoleError>(Counts { live: r.get(0), revoked: r.get(1) })
    };
    let tokens = counts("SELECT count(*) FILTER (WHERE NOT revoked), count(*) FILTER (WHERE revoked) FROM gk.tokens WHERE tenant = $1").await?;
    let api_keys = counts("SELECT count(*) FILTER (WHERE NOT revoked), count(*) FILTER (WHERE revoked) FROM gk.api_keys WHERE tenant = $1").await?;
    let children = if crate::db::has_table(c, "gk.token_children").await? {
        Some(counts("SELECT count(*) FILTER (WHERE NOT revoked), count(*) FILTER (WHERE revoked) FROM gk.token_children WHERE tenant = $1").await?)
    } else {
        None
    };
    let basic_logins = if crate::db::has_table(c, "gk.legacy_basic_users").await? {
        Some(c.query_one("SELECT count(*) FROM gk.legacy_basic_users WHERE tenant = $1", &[&id]).await?.get(0))
    } else {
        None
    };
    let settings: i64 = c.query_one("SELECT count(*) FROM gk.tenant_settings WHERE tenant = $1", &[&id]).await?.get(0);
    Ok(TenantDetail { tenant, plan_scopes, token_keys, tokens, api_keys, children, basic_logins, settings })
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct NewTenant {
    pub id: String,
    pub name: String,
    pub plan: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct Created {
    #[serde(flatten)]
    pub tenant: TenantRow,
    pub token_key: String,
    pub correlation_id: String,
}

fn check_name(name: &str) -> Result<&str, ConsoleError> {
    let t = name.trim();
    if t.is_empty() || t.len() > 120 || t != name || name.chars().any(char::is_control) {
        return Err(ConsoleError::bad_request("name: 1-120 characters of one line, without surrounding blanks"));
    }
    Ok(name)
}

/// A token key id for a key made at business time `at`: `k`, the year, then four hex digits.
pub fn new_kid(at: i64) -> Result<String, ConsoleError> {
    let year = &crate::clock::fmt(at)[..4];
    Ok(format!("k{}{}", year, crate::random::hex(2)?))
}

/// Create a tenant on an existing plan, with an active token key.
pub async fn create(conn: &mut Conn, op: &Operator, at: i64, new: &NewTenant) -> Result<Created, ConsoleError> {
    crate::ids::tenant(&new.id)?;
    crate::ids::plan(&new.plan)?;
    check_name(&new.name)?;
    let tx = conn.transaction().await?;
    if !crate::plans::exists(&tx, &new.plan).await? {
        return Err(ConsoleError::new("unknown_plan").detail(new.plan.clone()));
    }
    let inserted = tx
        .execute("INSERT INTO gk.tenants (id, name, plan) VALUES ($1, $2, $3) ON CONFLICT (id) DO NOTHING", &[&new.id, &new.name, &new.plan])
        .await?;
    if inserted == 0 {
        return Err(ConsoleError::new("conflict").detail(format!("tenant {} exists", new.id)));
    }
    let kid = new_kid(at)?;
    let secret = crate::random::bytes(32)?;
    tx.execute("INSERT INTO gk.token_keys (tenant, kid, secret, active) VALUES ($1, $2, $3, true)", &[&new.id, &kid, &secret])
        .await?;
    let change = Change::new(Topic::Tenants, "tenant.create", new.id.clone())
        .tenant(&new.id)
        .detail(format!("Account created on the {} plan", new.plan))
        .fields(json!({ "name": new.name, "plan": new.plan, "token_key": kid }));
    let correlation_id = changes::record(&tx, op, at, &change).await?;
    tx.commit().await?;
    Ok(Created { tenant: TenantRow { id: new.id.clone(), name: new.name.clone(), plan: new.plan.clone() }, token_key: kid, correlation_id })
}

#[derive(Debug, Clone, Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TenantPatch {
    pub name: Option<String>,
    pub plan: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Updated {
    #[serde(flatten)]
    pub tenant: TenantRow,
    pub previous: TenantRow,
    /// After a plan change: live root tokens issued before it, which keep the scopes they were
    /// issued with until they expire or are revoked.
    pub tokens_keeping_old_scopes: Option<i64>,
    pub correlation_id: Option<String>,
}

/// Rename a tenant or move it to another plan (or both, in one change).
pub async fn update(conn: &mut Conn, op: &Operator, at: i64, id: &str, patch: &TenantPatch) -> Result<Updated, ConsoleError> {
    crate::ids::tenant(id)?;
    if let Some(n) = &patch.name {
        check_name(n)?;
    }
    if let Some(p) = &patch.plan {
        crate::ids::plan(p)?;
    }
    let tx = conn.transaction().await?;
    let r = tx
        .query_opt("SELECT id, name, plan FROM gk.tenants WHERE id = $1 FOR UPDATE", &[&id])
        .await?
        .ok_or_else(|| ConsoleError::not_found(format!("tenant {}", id)))?;
    let previous = TenantRow { id: r.get(0), name: r.get(1), plan: r.get(2) };
    let name = patch.name.clone().unwrap_or_else(|| previous.name.clone());
    let plan = patch.plan.clone().unwrap_or_else(|| previous.plan.clone());
    let now = TenantRow { id: id.to_string(), name: name.clone(), plan: plan.clone() };
    if now == previous {
        return Ok(Updated { tenant: now, previous, tokens_keeping_old_scopes: None, correlation_id: None });
    }
    let plan_changed = plan != previous.plan;
    if plan_changed && !crate::plans::exists(&tx, &plan).await? {
        return Err(ConsoleError::new("unknown_plan").detail(plan));
    }
    tx.execute("UPDATE gk.tenants SET name = $2, plan = $3 WHERE id = $1", &[&id, &name, &plan]).await?;
    let tokens_keeping_old_scopes = if plan_changed {
        Some(tx.query_one("SELECT count(*) FROM gk.tokens WHERE tenant = $1 AND NOT revoked", &[&id]).await?.get::<_, i64>(0))
    } else {
        None
    };
    let (action, detail) = match (plan_changed, name != previous.name) {
        (true, true) => ("tenant.update", format!("Account renamed and moved to the {} plan", plan)),
        (true, false) => ("tenant.plan", format!("Account moved from the {} plan to the {} plan", previous.plan, plan)),
        _ => ("tenant.rename", "Account renamed".to_string()),
    };
    let change = Change::new(Topic::Tenants, action, id.to_string())
        .tenant(id)
        .detail(detail)
        .fields(json!({ "previous": { "name": previous.name, "plan": previous.plan }, "name": name, "plan": plan }));
    let correlation_id = changes::record(&tx, op, at, &change).await?;
    tx.commit().await?;
    Ok(Updated { tenant: now, previous, tokens_keeping_old_scopes, correlation_id: Some(correlation_id) })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names() {
        assert!(check_name("Dev Co GmbH").is_ok());
        assert!(check_name("").is_err());
        assert!(check_name(" Dev").is_err());
        assert!(check_name("Dev\nCo").is_err());
        assert!(check_name(&"x".repeat(121)).is_err());
    }

    #[test]
    fn key_ids_carry_the_year() {
        let kid = new_kid(1_772_442_000).unwrap();
        assert!(kid.starts_with("k2026"), "{}", kid);
        assert_eq!(kid.len(), 9);
        assert!(kid[5..].chars().all(|c| c.is_ascii_hexdigit()));
    }

    #[test]
    fn patches_refuse_unknown_fields() {
        assert!(serde_json::from_str::<TenantPatch>(r#"{"plan": "growth"}"#).is_ok());
        assert!(serde_json::from_str::<TenantPatch>(r#"{"tier": "gold"}"#).is_err());
        assert!(serde_json::from_str::<NewTenant>(r#"{"id": "t-x", "name": "X"}"#).is_err());
    }
}
