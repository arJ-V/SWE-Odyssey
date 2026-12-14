//! The credential inventory and revocation (ADR 0002, ADR 0011).
//!
//! A tenant's credentials, as the console lists them:
//! - **root tokens** (gk.tokens), each with the children minted from it (chains.rs);
//! - **children** recorded by the child endpoint (gk.token_children), under their root, or as
//!   orphans;
//! - **API keys** (gk.api_keys), by name; a name rotated keeps its revoked keys beside the live one;
//! - **legacy Basic logins** (gk.legacy_basic_users), listed only while the database has the table;
//! - **token keys** (gk.token_keys) by id and state.
//!
//! The inventory never shows a secret: no token text, no key, no hash beyond twelve digits, no
//! token key secret, no Basic password hash or salt.
//!
//! Revocation sets `revoked` on the row (`gk.tokens`, `gk.token_children`, `gk.api_keys`) and
//! notifies the gateway (`credentials`), whose next snapshot refuses the credential
//! (`token_revoked`, or `key_invalid` for a key). Revoking a root token or a child does not revoke
//! the children minted from it: the inventory shows them, with `ancestor_revoked`, and
//! `POST /api/v1/credentials/{id}/revoke` with `"with_children": true` revokes the whole subtree in
//! the same change.
use crate::chains::{self, Forest};
use crate::changes::{self, Change, Topic};
use crate::db::{has_table, Conn};
use crate::error::ConsoleError;
use crate::ids::CredentialRef;
use crate::model::{ApiKeyRow, BasicLoginRow, ChildRow, TokenKeyRow, TokenRow};
use crate::operators::Operator;
use serde::{Deserialize, Serialize};
use serde_json::json;
use tokio_postgres::{Client, GenericClient};

/// Credential kinds the inventory can list (`?kind=`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    Token,
    Child,
    Key,
    Basic,
}

impl Kind {
    pub fn parse(s: &str) -> Result<Kind, ConsoleError> {
        match s {
            "token" => Ok(Kind::Token),
            "child" => Ok(Kind::Child),
            "key" => Ok(Kind::Key),
            "basic" => Ok(Kind::Basic),
            other => Err(ConsoleError::bad_request(format!("kind: {} is not token, child, key or basic", other))),
        }
    }
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct InventoryFilter {
    /// Only one kind.
    pub kind: Option<String>,
    /// Include revoked and expired credentials (default: live ones only, but a revoked root with
    /// live children is always shown, so the children have a place).
    #[serde(default)]
    pub all: bool,
    /// Only root tokens whose subject starts with this.
    pub sub: Option<String>,
}

#[derive(Debug, Clone, Serialize, Default)]
pub struct Inventory {
    pub tenant: String,
    /// Business time the inventory was taken at (expiry is judged against it).
    pub at: i64,
    pub tokens: Forest,
    pub api_keys: Vec<ApiKeyRow>,
    /// `None` when the database has no Basic logins table.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub basic_logins: Option<Vec<BasicLoginRow>>,
    pub token_keys: Vec<TokenKeyRow>,
    /// The kinds this database can hold, in display order (the UI's tabs).
    pub kinds: Vec<Kind>,
}

fn token_row(r: &tokio_postgres::Row) -> TokenRow {
    TokenRow { jti: r.get(0), tenant: r.get(1), sub: r.get(2), scopes: r.get(3), issued_at: r.get(4), exp: r.get(5), revoked: r.get(6) }
}

const TOKEN_COLUMNS: &str = "jti, tenant, sub, scopes, issued_at, exp, revoked";

fn child_row(r: &tokio_postgres::Row) -> ChildRow {
    ChildRow {
        jti: r.get(0),
        parent_jti: r.get(1),
        tenant: r.get(2),
        scopes: r.get(3),
        path_prefix: r.get(4),
        label: r.get(5),
        exp: r.get(6),
        revoked: r.get(7),
    }
}

const CHILD_COLUMNS: &str = "jti, parent_jti, tenant, scopes, path_prefix, label, exp, revoked";

fn key_row(r: &tokio_postgres::Row) -> ApiKeyRow {
    ApiKeyRow { tenant: r.get(0), name: r.get(1), scopes: r.get(2), revoked: r.get(3), hash_prefix: r.get(4) }
}

const KEY_COLUMNS: &str = "tenant, name, scopes, revoked, left(key_hash, 12)";

/// The kinds the database can hold: Basic logins and endpoint children only while their tables
/// exist.
pub async fn kinds(c: &Client) -> Result<Vec<Kind>, ConsoleError> {
    let mut k = vec![Kind::Token];
    if has_table(c, "gk.token_children").await? {
        k.push(Kind::Child);
    }
    k.push(Kind::Key);
    if has_table(c, "gk.legacy_basic_users").await? {
        k.push(Kind::Basic);
    }
    Ok(k)
}

pub async fn inventory(c: &Client, tenant: &str, f: &InventoryFilter, now: i64) -> Result<Inventory, ConsoleError> {
    crate::ids::tenant(tenant)?;
    crate::tenants::get(c, tenant).await?;
    let only = f.kind.as_deref().map(Kind::parse).transpose()?;
    let kinds = kinds(c).await?;
    if let Some(k) = only {
        if !kinds.contains(&k) {
            return Err(ConsoleError::bad_request(format!("kind: this database holds no {:?} credentials", k).to_lowercase()));
        }
    }
    let want = |k: Kind| only.map(|o| o == k).unwrap_or(true);
    let sub_like = f.sub.as_deref().map(crate::db::like_prefix);

    let mut roots = Vec::new();
    let mut children = Vec::new();
    if want(Kind::Token) || want(Kind::Child) {
        roots = c
            .query(
                &format!(
                    "SELECT {} FROM gk.tokens WHERE tenant = $1 AND ($2::text IS NULL OR sub LIKE $2) ORDER BY issued_at, jti",
                    TOKEN_COLUMNS
                ),
                &[&tenant, &sub_like],
            )
            .await?
            .iter()
            .map(token_row)
            .collect::<Vec<_>>();
        if kinds.contains(&Kind::Child) {
            children = c
                .query(&format!("SELECT {} FROM gk.token_children WHERE tenant = $1 ORDER BY jti", CHILD_COLUMNS), &[&tenant])
                .await?
                .iter()
                .map(child_row)
                .collect();
        }
    }
    let mut forest = chains::build(roots, children, now);
    if !f.all {
        // Live children, and every root that is live or has a live child under it.
        for r in &mut forest.roots {
            r.children.retain(|c| c.live());
        }
        forest.roots.retain(|r| (!r.token.revoked && !r.expired) || !r.children.is_empty());
        forest.orphans.retain(|c| c.live());
    }
    if !want(Kind::Token) {
        // Children only: keep the roots as the children's headings, but only those with children.
        forest.roots.retain(|r| !r.children.is_empty());
    }
    if !want(Kind::Child) {
        for r in &mut forest.roots {
            r.children.clear();
        }
        forest.orphans.clear();
    }

    let api_keys = if want(Kind::Key) {
        c.query(
            &format!("SELECT {} FROM gk.api_keys WHERE tenant = $1 AND ($2 OR NOT revoked) ORDER BY name, revoked, key_hash", KEY_COLUMNS),
            &[&tenant, &f.all],
        )
        .await?
        .iter()
        .map(key_row)
        .collect()
    } else {
        Vec::new()
    };

    let basic_logins = if kinds.contains(&Kind::Basic) && want(Kind::Basic) {
        let rows = c
            .query("SELECT login, tenant, scopes, contact FROM gk.legacy_basic_users WHERE tenant = $1 ORDER BY login", &[&tenant])
            .await?;
        Some(rows.iter().map(|r| BasicLoginRow { login: r.get(0), tenant: r.get(1), scopes: r.get(2), contact: r.get(3) }).collect())
    } else {
        None
    };

    let token_keys = crate::tenants::token_keys(c, tenant).await?;
    Ok(Inventory { tenant: tenant.to_string(), at: now, tokens: forest, api_keys, basic_logins, token_keys, kinds })
}

/// One credential, wherever it is recorded.
#[derive(Debug, Clone, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Credential {
    Token {
        #[serde(flatten)]
        token: TokenRow,
        expired: bool,
        /// Children recorded with this token as parent (direct only); `None` without the table.
        children: Option<Vec<String>>,
    },
    Child {
        #[serde(flatten)]
        child: chains::ChildEntry,
    },
    Key {
        /// Every key recorded under the name, the live one first.
        keys: Vec<ApiKeyRow>,
    },
}

pub async fn show(c: &Client, id: &str, now: i64) -> Result<Credential, ConsoleError> {
    match CredentialRef::parse(id)? {
        CredentialRef::Token(jti) => {
            let has_children = has_table(c, "gk.token_children").await?;
            if let Some(r) = c.query_opt(&format!("SELECT {} FROM gk.tokens WHERE jti = $1", TOKEN_COLUMNS), &[&jti]).await? {
                let token = token_row(&r);
                let children = if has_children {
                    Some(
                        c.query("SELECT jti FROM gk.token_children WHERE parent_jti = $1 ORDER BY jti", &[&jti])
                            .await?
                            .iter()
                            .map(|r| r.get::<_, String>(0))
                            .collect(),
                    )
                } else {
                    None
                };
                let expired = token.exp <= now;
                return Ok(Credential::Token { token, expired, children });
            }
            if has_children {
                if let Some(r) = c.query_opt("SELECT tenant FROM gk.token_children WHERE jti = $1", &[&jti]).await? {
                    let tenant: String = r.get(0);
                    let inv = inventory(c, &tenant, &InventoryFilter { all: true, ..Default::default() }, now).await?;
                    if let Some(entry) = inv.tokens.child(&jti) {
                        return Ok(Credential::Child { child: entry.clone() });
                    }
                }
            }
            Err(ConsoleError::not_found(format!("credential token:{} (no root token or child has that id)", jti)))
        }
        CredentialRef::Key { tenant, name } => {
            let keys: Vec<ApiKeyRow> = c
                .query(
                    &format!("SELECT {} FROM gk.api_keys WHERE tenant = $1 AND name = $2 ORDER BY revoked, key_hash", KEY_COLUMNS),
                    &[&tenant, &name],
                )
                .await?
                .iter()
                .map(key_row)
                .collect();
            if keys.is_empty() {
                return Err(ConsoleError::not_found(format!("credential key:{}/{}", tenant, name)));
            }
            Ok(Credential::Key { keys })
        }
    }
}

#[derive(Debug, Clone, Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RevokeRequest {
    /// Why: kept in the audit entry's internal text (a ticket number, "lost laptop").
    #[serde(default)]
    pub reason: String,
    /// Also revoke every child minted from the token, at any depth.
    #[serde(default)]
    pub with_children: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct Revoked {
    pub credential: String,
    pub tenant: String,
    /// Token ids or key labels revoked by this change.
    pub revoked: Vec<String>,
    pub correlation_id: String,
}

async fn subtree<C: GenericClient>(c: &C, jti: &str) -> Result<Vec<String>, ConsoleError> {
    let rows = c
        .query(
            "WITH RECURSIVE sub(jti, depth) AS ( \
               SELECT jti, 1 FROM gk.token_children WHERE parent_jti = $1 \
               UNION SELECT c.jti, s.depth + 1 FROM gk.token_children c JOIN sub s ON c.parent_jti = s.jti WHERE s.depth < $2) \
             SELECT DISTINCT c.jti FROM sub s JOIN gk.token_children c ON c.jti = s.jti WHERE NOT c.revoked ORDER BY c.jti",
            &[&jti, &(chains::MAX_DEPTH as i32)],
        )
        .await?;
    Ok(rows.iter().map(|r| r.get(0)).collect())
}

fn check_reason(reason: &str) -> Result<&str, ConsoleError> {
    if reason.len() > 300 || reason.chars().any(char::is_control) {
        return Err(ConsoleError::bad_request("reason: one line, at most 300 characters"));
    }
    Ok(reason.trim())
}

/// Revoke a root token, a child or every live key of a name. Refuses (409 `not_revocable`) a
/// credential that is already revoked, so that a repeated click never records a second change.
pub async fn revoke(conn: &mut Conn, op: &Operator, at: i64, id: &str, req: &RevokeRequest) -> Result<Revoked, ConsoleError> {
    let reason = check_reason(&req.reason)?.to_string();
    let cref = CredentialRef::parse(id)?;
    let has_children = has_table(&**conn, "gk.token_children").await?;
    let tx = conn.transaction().await?;
    let (tenant, mut revoked, what) = match &cref {
        CredentialRef::Token(jti) => {
            if let Some(r) = tx.query_opt("SELECT tenant, revoked FROM gk.tokens WHERE jti = $1 FOR UPDATE", &[jti]).await? {
                let (tenant, was): (String, bool) = (r.get(0), r.get(1));
                if was && !req.with_children {
                    return Err(ConsoleError::new("not_revocable").detail(format!("token:{} is already revoked", jti)));
                }
                if !was {
                    tx.execute("UPDATE gk.tokens SET revoked = true WHERE jti = $1", &[jti]).await?;
                }
                (tenant, if was { vec![] } else { vec![format!("token:{}", jti)] }, "root token")
            } else if has_children {
                let r = tx
                    .query_opt("SELECT tenant, revoked FROM gk.token_children WHERE jti = $1 FOR UPDATE", &[jti])
                    .await?
                    .ok_or_else(|| ConsoleError::not_found(format!("credential token:{}", jti)))?;
                let (tenant, was): (String, bool) = (r.get(0), r.get(1));
                if was && !req.with_children {
                    return Err(ConsoleError::new("not_revocable").detail(format!("token:{} is already revoked", jti)));
                }
                if !was {
                    tx.execute("UPDATE gk.token_children SET revoked = true WHERE jti = $1", &[jti]).await?;
                }
                (tenant, if was { vec![] } else { vec![format!("token:{}", jti)] }, "child token")
            } else {
                return Err(ConsoleError::not_found(format!("credential token:{}", jti)));
            }
        }
        CredentialRef::Key { tenant, name } => {
            if req.with_children {
                return Err(ConsoleError::bad_request("with_children: API keys have no children"));
            }
            let n = tx
                .execute("UPDATE gk.api_keys SET revoked = true WHERE tenant = $1 AND name = $2 AND NOT revoked", &[tenant, name])
                .await?;
            if n == 0 {
                let any = tx.query_opt("SELECT 1 FROM gk.api_keys WHERE tenant = $1 AND name = $2", &[tenant, name]).await?;
                return Err(match any {
                    Some(_) => ConsoleError::new("not_revocable").detail(format!("{} has no live key", cref.label())),
                    None => ConsoleError::not_found(format!("credential {}", cref.label())),
                });
            }
            (tenant.clone(), vec![cref.label()], "API key")
        }
    };
    if req.with_children {
        if let CredentialRef::Token(jti) = &cref {
            if has_children {
                let below = subtree(&tx, jti).await?;
                if !below.is_empty() {
                    tx.execute("UPDATE gk.token_children SET revoked = true WHERE jti = ANY($1) AND NOT revoked", &[&below]).await?;
                }
                revoked.extend(below.into_iter().map(|j| format!("token:{}", j)));
            }
        }
        if revoked.is_empty() {
            return Err(ConsoleError::new("not_revocable").detail(format!("{} and every child minted from it are already revoked", cref.label())));
        }
    }
    let article = if what.starts_with('A') { "An" } else { "A" };
    let detail = match revoked.len() {
        0 => format!("{} {}'s children were revoked", article, what),
        1 => format!("{} {} was revoked ({})", article, what, revoked[0]),
        n => format!("{} {} and {} credential(s) derived from it were revoked", article, what, n - 1),
    };
    let change = Change::new(Topic::Credentials, "credential.revoke", cref.label())
        .tenant(&tenant)
        .detail(detail)
        .internal(reason.clone())
        .fields(json!({ "credential": cref.label(), "revoked": revoked, "with_children": req.with_children }));
    let correlation_id = changes::record(&tx, op, at, &change).await?;
    tx.commit().await?;
    Ok(Revoked { credential: cref.label(), tenant, revoked, correlation_id })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn kinds_parse() {
        assert_eq!(Kind::parse("child").unwrap(), Kind::Child);
        assert_eq!(Kind::parse("basic").unwrap(), Kind::Basic);
        assert!(Kind::parse("cert").is_err());
    }

    #[test]
    fn reasons_are_one_short_line() {
        assert_eq!(check_reason("  ticket 9182 ").unwrap(), "ticket 9182");
        assert!(check_reason("a\nb").is_err());
        assert!(check_reason(&"x".repeat(301)).is_err());
    }

    #[test]
    fn revoke_requests_refuse_unknown_fields() {
        assert!(serde_json::from_str::<RevokeRequest>(r#"{"reason": "lost", "with_children": true}"#).is_ok());
        assert!(serde_json::from_str::<RevokeRequest>(r#"{}"#).is_ok());
        assert!(serde_json::from_str::<RevokeRequest>(r#"{"cascade": true}"#).is_err());
    }

    #[test]
    fn credentials_serialise_with_their_kind() {
        let c = Credential::Key {
            keys: vec![ApiKeyRow { tenant: "t-devco".into(), name: "sync".into(), scopes: vec![], revoked: false, hash_prefix: "abc".into() }],
        };
        let v = serde_json::to_value(&c).unwrap();
        assert_eq!(v["kind"], "key");
        assert_eq!(v["keys"][0]["name"], "sync");
    }
}
