//! `POST /oauth/token` (router.rs::local_routes; ADR 0014): the client-credentials grant. A client
//! presents its API key as the bearer credential and a form body
//! `grant_type=client_credentials[&scope=...][&expires_in=...]`; it is answered
//! `{"access_token", "token_type": "Bearer", "expires_in", "scope"}` with `Cache-Control: no-store`.
//! Refusals are the house's errors (ADR 0006), rendered by the trace slot like any other.
//!
//! The decision is gk_auth::issuer's. This handler reads what it decides on and records what it
//! issues, in one transaction: the key's row (`FOR SHARE`, so a revocation either lands before the
//! issue and refuses it, or waits for it and then also reaches the new token through its
//! `client:<name>` record), the tenant's plan and that plan's scopes, the tenant's token keys; then
//! the new `gk.tokens` row. Nothing on the proxy path reads the database: an issued token is
//! verified from the snapshot like every root token.
use axum::body::Body;
use axum::extract::Json;
use axum::response::{IntoResponse, Response};
use gk_auth::issuer::{self, AtIssue, Client, Grant, Issued, KeyRing, Media, Params, LIFETIMES};
use gk_auth::{apikey, Principal};
use gk_core::error::AppError;
use gk_core::snapshot::{self, Snapshot};
use gk_core::{clock, db};
use http::header::{AUTHORIZATION, CACHE_CONTROL, CONTENT_TYPE, PRAGMA};
use http::{HeaderMap, Request};
use std::io::Read;

/// A token request is a handful of parameters; anything larger is not one.
const MAX_BODY: usize = 16 * 1024;

const CLIENT_SQL: &str = "SELECT scopes FROM gk.api_keys WHERE key_hash = $1 AND tenant = $2 AND name = $3 AND NOT revoked FOR SHARE";
const PLAN_SQL: &str = "SELECT t.plan, coalesce(array_agg(ps.scope ORDER BY ps.scope) FILTER (WHERE ps.scope IS NOT NULL), '{}'::text[]) \
     FROM gk.tenants t LEFT JOIN gk.plan_scopes ps ON ps.plan = t.plan WHERE t.id = $1 GROUP BY t.plan";
const KEYS_SQL: &str = "SELECT kid, secret, active, retired FROM gk.token_keys WHERE tenant = $1";
const RECORD_SQL: &str = "INSERT INTO gk.tokens (jti, tenant, sub, scopes, issued_at, exp, revoked) VALUES ($1, $2, $3, $4, $5, $6, false)";

fn internal(what: &str, e: impl std::fmt::Display) -> AppError {
    AppError::new("internal", "oauth").detail(format!("{}: {}", what, e))
}

/// The API key the auth slot authenticated, as presented: the issuer looks its row up by hash.
fn presented_key(h: &HeaderMap) -> Option<&str> {
    let value = h.get(AUTHORIZATION)?.to_str().ok()?.strip_prefix("Bearer ")?.trim();
    apikey::takes(value).then_some(value)
}

/// The body's media type; a request with none is read as the form RFC 6749 asks for.
fn media(h: &HeaderMap) -> Result<Media, AppError> {
    match h.get(CONTENT_TYPE).map(|v| v.to_str().unwrap_or("")) {
        None => Ok(Media::Form),
        Some(ct) => Media::of(ct).ok_or_else(|| {
            AppError::new("bad_request", "oauth").detail("send the parameters as application/x-www-form-urlencoded (or application/json)")
        }),
    }
}

fn fresh_jti() -> Result<String, AppError> {
    let mut buf = [0u8; 12];
    std::fs::File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut buf)).map_err(|e| internal("/dev/urandom", e))?;
    issuer::new_jti(&buf)
}

async fn issue_and_record(snap: &Snapshot, client: Client, key_hash: &str, grant: &Grant) -> Result<Issued, AppError> {
    let mut conn = db::connect().await.map_err(|e| internal("database", e))?;
    let tx = conn.transaction().await.map_err(|e| internal("begin", e))?;
    let row = tx.query_opt(CLIENT_SQL, &[&key_hash, &client.tenant, &client.name]).await.map_err(|e| internal("api_keys", e))?;
    let scopes = row.map(|r| r.try_get::<_, Vec<String>>(0)).transpose().map_err(|e| internal("api_keys", e))?;
    let client = client.confirmed(scopes)?;
    let Some(plan_row) = tx.query_opt(PLAN_SQL, &[&client.tenant]).await.map_err(|e| internal("plan", e))? else {
        return Err(AppError::new("tenant_unknown", "oauth").detail(client.tenant.clone()));
    };
    let plan: String = plan_row.try_get(0).map_err(|e| internal("plan", e))?;
    let plan_scopes: Vec<String> = plan_row.try_get(1).map_err(|e| internal("plan", e))?;
    let mut key_rows = Vec::new();
    for r in tx.query(KEYS_SQL, &[&client.tenant]).await.map_err(|e| internal("token_keys", e))? {
        let read = (r.try_get::<_, String>(0), r.try_get::<_, Vec<u8>>(1), r.try_get::<_, bool>(2), r.try_get::<_, bool>(3));
        match read {
            (Ok(kid), Ok(secret), Ok(active), Ok(retired)) => key_rows.push((kid, secret, active, retired)),
            _ => return Err(internal("token_keys", "unreadable row")),
        }
    }
    let keys = KeyRing::new(&client.tenant, key_rows).map_err(|why| internal("token_keys", why))?;
    let at = AtIssue { client: &client, plan: &plan, plan_scopes: &plan_scopes, keys: &keys, now: clock::now().as_secs() };
    let issued = issuer::issue(snap, &at, grant, fresh_jti()?)?;
    let rec = issued.record();
    tx.execute(RECORD_SQL, &[&rec.jti, &rec.tenant, &rec.sub, &rec.scopes, &rec.issued_at, &rec.exp])
        .await
        .map_err(|e| internal("tokens", e))?;
    tx.commit().await.map_err(|e| internal("commit", e))?;
    eprintln!(
        "gatekeep: oauth: issued {} to {} (plan {}, key {}, {} s, scopes {})",
        rec.jti,
        client.id(),
        issued.plan,
        issued.kid,
        rec.exp - rec.issued_at,
        rec.scopes.join(" ")
    );
    Ok(issued)
}

async fn answer(req: Request<Body>) -> Result<Response, AppError> {
    let principal = req.extensions().get::<Principal>().cloned().ok_or_else(|| AppError::new("token_required", "oauth"))?;
    let client = Client::of(&principal)?;
    let key_hash = presented_key(req.headers())
        .map(apikey::hash)
        .ok_or_else(|| AppError::new("credential_not_accepted", "oauth").detail("a client presents its API key as the bearer credential"))?;
    let media = media(req.headers())?;
    let body = axum::body::to_bytes(req.into_body(), MAX_BODY)
        .await
        .map_err(|_| AppError::new("bad_request", "oauth").detail(format!("body unreadable or over {} bytes", MAX_BODY)))?;
    let params = Params::parse(media, &body).map_err(|why| AppError::new("bad_request", "oauth").detail(why))?;
    let grant = Grant::from_params(&params, &LIFETIMES)?;
    let snap = snapshot::current();
    let issued = issue_and_record(&snap, client, &key_hash, &grant).await?;
    Ok(([(CACHE_CONTROL, "no-store"), (PRAGMA, "no-cache")], Json(issued.response())).into_response())
}

/// `POST /oauth/token`.
pub async fn token(req: Request<Body>) -> Response {
    match answer(req).await {
        Ok(resp) => resp,
        Err(e) => e.into_response(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use http::HeaderValue;

    fn headers(pairs: &[(http::header::HeaderName, &str)]) -> HeaderMap {
        let mut h = HeaderMap::new();
        for (name, value) in pairs {
            h.insert(name.clone(), HeaderValue::from_str(value).expect("header value"));
        }
        h
    }

    #[test]
    fn only_a_bearer_api_key_is_a_presented_key() {
        assert_eq!(presented_key(&headers(&[(AUTHORIZATION, "Bearer gkk_abc")])), Some("gkk_abc"));
        assert_eq!(presented_key(&headers(&[(AUTHORIZATION, "Bearer  gkk_abc ")])), Some("gkk_abc"));
        assert_eq!(presented_key(&headers(&[(AUTHORIZATION, "Bearer gk1.e30.sig")])), None);
        assert_eq!(presented_key(&headers(&[(AUTHORIZATION, "Basic Ym90OnB3")])), None);
        assert_eq!(presented_key(&headers(&[])), None);
    }

    #[test]
    fn the_body_is_a_form_unless_it_says_json() {
        assert_eq!(media(&headers(&[])).ok(), Some(Media::Form));
        assert_eq!(media(&headers(&[(CONTENT_TYPE, "application/x-www-form-urlencoded")])).ok(), Some(Media::Form));
        assert_eq!(media(&headers(&[(CONTENT_TYPE, "application/json; charset=utf-8")])).ok(), Some(Media::Json));
        assert_eq!(media(&headers(&[(CONTENT_TYPE, "multipart/form-data; boundary=x")])).err().map(|e| e.code), Some("bad_request"));
    }

    #[test]
    fn the_statements_read_no_database_clock() {
        for sql in [CLIENT_SQL, PLAN_SQL, KEYS_SQL, RECORD_SQL] {
            let lower = sql.to_ascii_lowercase();
            assert!(!lower.contains("now()") && !lower.contains("current_timestamp"), "{}", sql);
        }
        assert!(CLIENT_SQL.contains("NOT revoked") && CLIENT_SQL.ends_with("FOR SHARE"));
    }

    #[test]
    fn jti_is_fresh_each_time() {
        let a = fresh_jti().ok();
        let b = fresh_jti().ok();
        assert!(a.as_deref().map(|j| j.starts_with("t-") && j.len() == 26).unwrap_or(false), "{:?}", a);
        assert_ne!(a, b);
    }
}
