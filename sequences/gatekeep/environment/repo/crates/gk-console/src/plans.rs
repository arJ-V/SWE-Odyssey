//! Plans and the scopes each grants (gk.plan_scopes), against the scope catalog (gk.scopes, the
//! reference seed `db/seed/scopes.sql`).
//!
//! A plan is not a row of its own: it exists while it grants at least one scope. A tenant names
//! its plan (gk.tenants.plan). What a plan grants is read when a credential is issued: a root
//! token's scopes are fixed at issue (ADR 0002), so adding a scope to a plan reaches its tenants'
//! new tokens, and removing one does not take it from tokens already issued. The console says so
//! in every plan change's response and in the audit entry.
//!
//! The scope catalog is code-owned: a scope is added by a release (a seed change), never here. A
//! plan may grant only catalog scopes.
use crate::changes::{self, Change, Topic};
use crate::db::Conn;
use crate::error::ConsoleError;
use crate::operators::Operator;
use serde::Serialize;
use serde_json::json;
use tokio_postgres::{Client, GenericClient};

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct Plan {
    pub name: String,
    pub scopes: Vec<String>,
    pub tenants: i64,
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct CatalogScope {
    pub scope: String,
    pub description: String,
    /// Plans that grant it.
    pub plans: Vec<String>,
}

pub async fn exists<C: GenericClient>(c: &C, plan: &str) -> Result<bool, ConsoleError> {
    Ok(c.query_opt("SELECT 1 FROM gk.plan_scopes WHERE plan = $1 LIMIT 1", &[&plan]).await?.is_some())
}

pub async fn scopes_of<C: GenericClient>(c: &C, plan: &str) -> Result<Vec<String>, ConsoleError> {
    let rows = c.query("SELECT scope FROM gk.plan_scopes WHERE plan = $1 ORDER BY scope", &[&plan]).await?;
    Ok(rows.iter().map(|r| r.get(0)).collect())
}

/// Every plan that grants a scope or that a tenant names, with its scopes and how many tenants are
/// on it. A plan that tenants name but that grants nothing is listed with no scopes: its tenants'
/// new credentials get none, which is worth seeing.
pub async fn list(c: &Client) -> Result<Vec<Plan>, ConsoleError> {
    let rows = c
        .query(
            "WITH names AS (SELECT plan FROM gk.plan_scopes UNION SELECT plan FROM gk.tenants) \
             SELECT n.plan, \
               coalesce((SELECT array_agg(ps.scope ORDER BY ps.scope) FROM gk.plan_scopes ps WHERE ps.plan = n.plan), '{}'::text[]), \
               (SELECT count(*) FROM gk.tenants t WHERE t.plan = n.plan) \
             FROM names n ORDER BY n.plan",
            &[],
        )
        .await?;
    Ok(rows.iter().map(|r| Plan { name: r.get(0), scopes: r.get(1), tenants: r.get(2) }).collect())
}

pub async fn get(c: &Client, name: &str) -> Result<Plan, ConsoleError> {
    crate::ids::plan(name)?;
    let scopes = scopes_of(c, name).await?;
    let tenants: i64 = c.query_one("SELECT count(*) FROM gk.tenants WHERE plan = $1", &[&name]).await?.get(0);
    if scopes.is_empty() && tenants == 0 {
        return Err(ConsoleError::not_found(format!("plan {}", name)));
    }
    Ok(Plan { name: name.to_string(), scopes, tenants })
}

/// The scope catalog with the plans granting each scope.
pub async fn catalog(c: &Client) -> Result<Vec<CatalogScope>, ConsoleError> {
    let rows = c
        .query(
            "SELECT s.scope, s.description, \
               coalesce((SELECT array_agg(ps.plan ORDER BY ps.plan) FROM gk.plan_scopes ps WHERE ps.scope = s.scope), '{}'::text[]) \
             FROM gk.scopes s ORDER BY s.scope",
            &[],
        )
        .await?;
    Ok(rows.iter().map(|r| CatalogScope { scope: r.get(0), description: r.get(1), plans: r.get(2) }).collect())
}

/// What a plan change did.
#[derive(Debug, Clone, Serialize)]
pub struct ScopeChange {
    pub plan: String,
    pub scope: String,
    pub granted: bool,
    pub changed: bool,
    /// Tenants on the plan.
    pub tenants: i64,
    /// Live root tokens of those tenants: issued before the change, they keep their scopes.
    pub tokens_unchanged: i64,
    pub correlation_id: Option<String>,
    pub note: &'static str,
}

const NOTE_GRANT: &str = "tenants on the plan get the scope on credentials issued from now on; tokens already issued keep their scopes";
const NOTE_REVOKE: &str = "credentials issued from now on lack the scope; tokens already issued keep it until they expire or are revoked";

/// Grant (`true`) or withdraw (`false`) one catalog scope on a plan.
pub async fn set_scope(conn: &mut Conn, op: &Operator, at: i64, plan: &str, scope: &str, grant: bool) -> Result<ScopeChange, ConsoleError> {
    crate::ids::plan(plan)?;
    crate::ids::scope(scope)?;
    let tx = conn.transaction().await?;
    if tx.query_opt("SELECT 1 FROM gk.scopes WHERE scope = $1", &[&scope]).await?.is_none() {
        return Err(ConsoleError::new("unknown_scope").detail(format!("{} is not in the scope catalog (db/seed/scopes.sql)", scope)));
    }
    let n = if grant {
        tx.execute("INSERT INTO gk.plan_scopes (plan, scope) VALUES ($1, $2) ON CONFLICT DO NOTHING", &[&plan, &scope]).await?
    } else {
        let remaining: i64 = tx.query_one("SELECT count(*) FROM gk.plan_scopes WHERE plan = $1 AND scope <> $2", &[&plan, &scope]).await?.get(0);
        let on_plan: i64 = tx.query_one("SELECT count(*) FROM gk.tenants WHERE plan = $1", &[&plan]).await?.get(0);
        if remaining == 0 && on_plan > 0 {
            return Err(ConsoleError::new("conflict").detail(format!(
                "{} is the last scope of {}, which {} tenant(s) are on; move them to another plan first",
                scope, plan, on_plan
            )));
        }
        tx.execute("DELETE FROM gk.plan_scopes WHERE plan = $1 AND scope = $2", &[&plan, &scope]).await?
    };
    let tenants: i64 = tx.query_one("SELECT count(*) FROM gk.tenants WHERE plan = $1", &[&plan]).await?.get(0);
    let tokens_unchanged: i64 = tx
        .query_one("SELECT count(*) FROM gk.tokens k JOIN gk.tenants t ON t.id = k.tenant WHERE t.plan = $1 AND NOT k.revoked", &[&plan])
        .await?
        .get(0);
    let mut out = ScopeChange {
        plan: plan.to_string(),
        scope: scope.to_string(),
        granted: grant,
        changed: n > 0,
        tenants,
        tokens_unchanged,
        correlation_id: None,
        note: if grant { NOTE_GRANT } else { NOTE_REVOKE },
    };
    if n == 0 {
        return Ok(out);
    }
    let change = Change::new(Topic::Plans, if grant { "plan.scope_add" } else { "plan.scope_remove" }, format!("plan:{}", plan))
        .internal(format!("{} tenant(s) on the plan; {} live token(s) keep their scopes", tenants, tokens_unchanged))
        .fields(json!({ "plan": plan, "scope": scope, "tenants": tenants }));
    out.correlation_id = Some(changes::record(&tx, op, at, &change).await?);
    tx.commit().await?;
    Ok(out)
}

/// The scopes a credential may be issued with on `plan`: those of `wanted` the plan grants, and
/// the ones it does not.
pub fn within_plan<'a>(plan_scopes: &[String], wanted: &'a [String]) -> (Vec<&'a str>, Vec<&'a str>) {
    let mut inside = Vec::new();
    let mut outside = Vec::new();
    for w in wanted {
        if plan_scopes.iter().any(|p| p == w) {
            inside.push(w.as_str());
        } else {
            outside.push(w.as_str());
        }
    }
    (inside, outside)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn within_plan_splits_wanted_scopes() {
        let plan = vec!["orders:read".to_string(), "orders:write".to_string()];
        let wanted = vec!["orders:read".to_string(), "bulk:export".to_string()];
        let (inside, outside) = within_plan(&plan, &wanted);
        assert_eq!(inside, vec!["orders:read"]);
        assert_eq!(outside, vec!["bulk:export"]);
        let (inside, outside) = within_plan(&plan, &[]);
        assert!(inside.is_empty() && outside.is_empty());
    }

    #[test]
    fn notes_say_issued_tokens_keep_their_scopes() {
        assert!(NOTE_GRANT.contains("already issued keep"));
        assert!(NOTE_REVOKE.contains("already issued keep"));
    }
}
