//! The JSON API, `/api/v1/` (docs/console/api.md is its reference). Every handler: authenticate
//! (`ApiOperator`), check the capability, parse and check the input, then read, or open a
//! transaction and write through the module that owns the table. Errors are `ConsoleError`s
//! (error.rs), rendered as `{"error": {...}}` with their status.
use super::ApiOperator;
use crate::error::{ConsoleError, Result};
use crate::operators::Can;
use crate::{changes, credentials, plans, policies, settings, tenants, App};
use axum::body::Bytes;
use axum::extract::rejection::{PathRejection, QueryRejection};
use axum::extract::{Path, Query, State};
use axum::response::{IntoResponse, Response};
use axum::Json;
use http::StatusCode;
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::sync::Arc;

type Q<T> = std::result::Result<Query<T>, QueryRejection>;
type P<T> = std::result::Result<Path<T>, PathRejection>;

fn query<T>(q: Q<T>) -> Result<T> {
    q.map(|Query(t)| t).map_err(|e| ConsoleError::bad_request(format!("query: {}", e.body_text())))
}

fn path<T>(p: P<T>) -> Result<T> {
    p.map(|Path(t)| t).map_err(|e| ConsoleError::bad_request(format!("path: {}", e.body_text())))
}

/// A JSON body, refused with `bad_request` (and serde's reason) when it does not fit `T`. An empty
/// body is read as `{}`, for requests whose fields are all optional.
pub fn body<T: DeserializeOwned>(bytes: &Bytes) -> Result<T> {
    let text: &[u8] = if bytes.iter().all(u8::is_ascii_whitespace) { b"{}" } else { &bytes[..] };
    serde_json::from_slice(text).map_err(|e| ConsoleError::bad_request(format!("body: {}", e)))
}

fn ok<T: Serialize>(v: T) -> Result<Response> {
    Ok(Json(v).into_response())
}

fn created<T: Serialize>(v: T) -> Result<Response> {
    Ok((StatusCode::CREATED, Json(v)).into_response())
}

// --- who --------------------------------------------------------------------------------------

pub async fn whoami(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator) -> Result<Response> {
    let (now, source) = crate::clock::business_now_with_source(&app.gateway).await;
    ok(json!({
        "operator": op.name,
        "team": op.team(),
        "can": op.can,
        "settings_namespaces": op.settings,
        "development": app.operators.development,
        "database": app.config.database,
        "read_only": app.config.read_only,
        "business_time": crate::clock::fmt(now),
        "clock": source,
    }))
}

// --- tenants ------------------------------------------------------------------------------------

pub async fn tenants(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, q: Q<tenants::ListFilter>) -> Result<Response> {
    op.require(Can::Read)?;
    let f = query(q)?;
    let c = app.pool.get().await?;
    let list = tenants::list(&c, &f).await?;
    ok(json!({ "tenants": list, "count": list.len() }))
}

pub async fn create_tenant(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, b: Bytes) -> Result<Response> {
    op.require(Can::Tenants)?;
    app.writable()?;
    let new: tenants::NewTenant = body(&b)?;
    let at = app.business_now().await;
    let mut c = app.pool.get().await?;
    created(tenants::create(&mut c, &op, at, &new).await?)
}

pub async fn tenant(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<String>) -> Result<Response> {
    op.require(Can::Read)?;
    let id = path(p)?;
    let c = app.pool.get().await?;
    ok(tenants::detail(&c, &id).await?)
}

pub async fn update_tenant(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<String>, b: Bytes) -> Result<Response> {
    op.require(Can::Tenants)?;
    app.writable()?;
    let id = path(p)?;
    let patch: tenants::TenantPatch = body(&b)?;
    let at = app.business_now().await;
    let mut c = app.pool.get().await?;
    ok(tenants::update(&mut c, &op, at, &id, &patch).await?)
}

// --- credentials --------------------------------------------------------------------------------

pub async fn inventory(
    State(app): State<Arc<App>>,
    ApiOperator(op): ApiOperator,
    p: P<String>,
    q: Q<credentials::InventoryFilter>,
) -> Result<Response> {
    op.require(Can::Read)?;
    let id = path(p)?;
    let f = query(q)?;
    let now = app.business_now().await;
    let c = app.pool.get().await?;
    ok(credentials::inventory(&c, &id, &f, now).await?)
}

pub async fn credential(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<String>) -> Result<Response> {
    op.require(Can::Read)?;
    let id = path(p)?;
    let now = app.business_now().await;
    let c = app.pool.get().await?;
    ok(credentials::show(&c, &id, now).await?)
}

pub async fn revoke(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<String>, b: Bytes) -> Result<Response> {
    op.require(Can::Revoke)?;
    app.writable()?;
    let id = path(p)?;
    let req: credentials::RevokeRequest = body(&b)?;
    let at = app.business_now().await;
    let mut c = app.pool.get().await?;
    ok(credentials::revoke(&mut c, &op, at, &id, &req).await?)
}

// --- settings -----------------------------------------------------------------------------------

#[derive(Debug, Default, Deserialize)]
pub struct SettingsQuery {
    pub tenant: Option<String>,
    pub prefix: Option<String>,
}

pub async fn tenant_settings(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<String>, q: Q<SettingsQuery>) -> Result<Response> {
    op.require(Can::Read)?;
    let id = path(p)?;
    let f = query(q)?;
    let c = app.pool.get().await?;
    tenants::get(&c, &id).await?;
    let list = settings::list(&c, Some(&id), f.prefix.as_deref()).await?;
    ok(json!({ "tenant": id, "settings": list }))
}

pub async fn all_settings(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, q: Q<SettingsQuery>) -> Result<Response> {
    op.require(Can::Read)?;
    let f = query(q)?;
    if let Some(t) = &f.tenant {
        crate::ids::tenant(t)?;
    }
    let c = app.pool.get().await?;
    let list = settings::list(&c, f.tenant.as_deref(), f.prefix.as_deref()).await?;
    ok(json!({ "settings": list, "count": list.len() }))
}

pub async fn setting_keys(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, q: Q<SettingsQuery>) -> Result<Response> {
    op.require(Can::Read)?;
    let f = query(q)?;
    let c = app.pool.get().await?;
    ok(json!({ "keys": settings::key_use(&c, f.prefix.as_deref()).await? }))
}

pub async fn setting(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<(String, String)>) -> Result<Response> {
    op.require(Can::Read)?;
    let (id, key) = path(p)?;
    crate::ids::tenant(&id)?;
    settings::check_key(&key)?;
    let c = app.pool.get().await?;
    match settings::get(&c, &id, &key).await? {
        Some(s) => ok(s),
        None => Err(ConsoleError::not_found(format!("{} has no setting {}", id, key))),
    }
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SettingValue {
    pub value: String,
}

pub async fn put_setting(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<(String, String)>, b: Bytes) -> Result<Response> {
    app.writable()?;
    let (id, key) = path(p)?;
    let v: SettingValue = body(&b)?;
    let at = app.business_now().await;
    let mut c = app.pool.get().await?;
    ok(settings::write(&mut c, &op, at, &id, &key, Some(&v.value)).await?)
}

pub async fn delete_setting(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<(String, String)>) -> Result<Response> {
    app.writable()?;
    let (id, key) = path(p)?;
    let at = app.business_now().await;
    let mut c = app.pool.get().await?;
    let w = settings::write(&mut c, &op, at, &id, &key, None).await?;
    if w.previous.is_none() {
        return Err(ConsoleError::not_found(format!("{} has no setting {}", id, key)));
    }
    ok(w)
}

// --- plans --------------------------------------------------------------------------------------

pub async fn plans(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator) -> Result<Response> {
    op.require(Can::Read)?;
    let c = app.pool.get().await?;
    ok(json!({ "plans": plans::list(&c).await? }))
}

pub async fn plan(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<String>) -> Result<Response> {
    op.require(Can::Read)?;
    let name = path(p)?;
    let c = app.pool.get().await?;
    ok(plans::get(&c, &name).await?)
}

pub async fn grant_scope(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<(String, String)>) -> Result<Response> {
    op.require(Can::Plans)?;
    app.writable()?;
    let (plan, scope) = path(p)?;
    let at = app.business_now().await;
    let mut c = app.pool.get().await?;
    ok(plans::set_scope(&mut c, &op, at, &plan, &scope, true).await?)
}

pub async fn withdraw_scope(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<(String, String)>) -> Result<Response> {
    op.require(Can::Plans)?;
    app.writable()?;
    let (plan, scope) = path(p)?;
    let at = app.business_now().await;
    let mut c = app.pool.get().await?;
    ok(plans::set_scope(&mut c, &op, at, &plan, &scope, false).await?)
}

pub async fn scopes(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator) -> Result<Response> {
    op.require(Can::Read)?;
    let c = app.pool.get().await?;
    ok(json!({ "scopes": plans::catalog(&c).await? }))
}

// --- policies -----------------------------------------------------------------------------------

pub async fn policy_status(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator) -> Result<Response> {
    op.require(Can::Read)?;
    let c = app.pool.get().await?;
    ok(policies::full_status(&c, app.config.repo.as_deref(), &app.gateway).await?)
}

pub async fn policy_history(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<(String, String)>) -> Result<Response> {
    op.require(Can::Read)?;
    let (layer, name) = path(p)?;
    let c = app.pool.get().await?;
    ok(json!({ "bundle": format!("{}/{}", layer, name), "versions": policies::history(&c, &layer, &name).await? }))
}

#[derive(Debug, Default, Deserialize)]
pub struct VersionQuery {
    pub version: Option<i32>,
}

pub async fn policy_source(
    State(app): State<Arc<App>>,
    ApiOperator(op): ApiOperator,
    p: P<(String, String)>,
    q: Q<VersionQuery>,
) -> Result<Response> {
    op.require(Can::Read)?;
    let (layer, name) = path(p)?;
    let v = query(q)?;
    let c = app.pool.get().await?;
    ok(policies::show(&c, &layer, &name, v.version).await?)
}

// --- changes and the gateway --------------------------------------------------------------------

#[derive(Debug, Default, Deserialize)]
pub struct ChangesQuery {
    pub tenant: Option<String>,
    pub limit: Option<i64>,
}

pub async fn changes(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, q: Q<ChangesQuery>) -> Result<Response> {
    op.require(Can::Read)?;
    let f = query(q)?;
    if let Some(t) = &f.tenant {
        crate::ids::tenant(t)?;
    }
    let c = app.pool.get().await?;
    ok(json!({ "changes": changes::list(&c, f.tenant.as_deref(), f.limit.unwrap_or(50)).await? }))
}

pub async fn tenant_changes(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator, p: P<String>, q: Q<ChangesQuery>) -> Result<Response> {
    op.require(Can::Read)?;
    let id = path(p)?;
    crate::ids::tenant(&id)?;
    let f = query(q)?;
    let c = app.pool.get().await?;
    ok(json!({ "tenant": id, "changes": changes::list(&c, Some(&id), f.limit.unwrap_or(50)).await? }))
}

pub async fn gateway(State(app): State<Arc<App>>, ApiOperator(op): ApiOperator) -> Result<Response> {
    op.require(Can::Read)?;
    match app.gateway.snapshot().await {
        Ok(s) => ok(json!({ "admin": app.gateway.base(), "snapshot": s })),
        Err(e) => Err(ConsoleError::new("gateway_unavailable").detail(e)),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_bodies_read_as_empty_objects() {
        let r: credentials::RevokeRequest = body(&Bytes::from_static(b"")).unwrap();
        assert!(!r.with_children);
        let r: credentials::RevokeRequest = body(&Bytes::from_static(b" \n")).unwrap();
        assert!(r.reason.is_empty());
    }

    #[test]
    fn bodies_that_do_not_fit_are_bad_requests() {
        let e = body::<SettingValue>(&Bytes::from_static(b"{\"val\": 1}")).unwrap_err();
        assert_eq!(e.code, "bad_request");
        assert!(e.detail.starts_with("body: "), "{}", e.detail);
        assert!(body::<SettingValue>(&Bytes::from_static(b"not json")).is_err());
        assert_eq!(body::<SettingValue>(&Bytes::from_static(b"{\"value\": \"15\"}")).unwrap().value, "15");
    }
}
