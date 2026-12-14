//! `GET /admin/explain` (admin listener): how the gateway decides a request on the snapshot in
//! force, and why. A diagnostic: it admits nothing, counts against no limit and writes no access
//! record. Runbook dashboards.md ("Explaining a decision"), alerts.md.
//!
//! It starts after the normalize slot, so it takes the canonical path (what an access record keeps
//! in `path`), and runs the checks that decide before an upstream sees a request, in the slots'
//! order (gateway/stack.toml): the route (or one of the gateway's own), the credential kinds the
//! route takes and a token's path prefix (auth), the credential's tenant (tenant), a write route's
//! scope and then the policy layers (policy). Limits are not consulted. For policy it lists every
//! rule of every bundle in force, with the conditions each one misses, and the decision the engine
//! makes (`engine::evaluate`, the policy slot's own call; the per-rule trace is explain's and says
//! whether it agrees).
//!
//! Query parameters: `path` and `method` (default GET), and the credential as one of
//! - `actor=key:<tenant>/<name>`: an API key of the snapshot;
//! - `actor=token:<jti>`: a root token, read from `gk.tokens` (one query);
//! - `kind=token|key`, `tenant`, `scopes` (comma-separated), `name` (a key) or `jti` (a token),
//!   optionally `prefix`: a credential described in full, issued or not.
//!
//! Or `correlation_id=<id>` alone: a replay of an access record (its method, canonical path and
//! actor) on today's snapshot, answered beside what the record says was decided then.
use axum::extract::{Json, Query};
use axum::http::{HeaderMap, Uri};
use axum::response::{IntoResponse, Response};
use gk_auth::token::Claims;
use gk_auth::Principal;
use gk_core::error::AppError;
use gk_core::ext::AuthKind;
use gk_core::snapshot::{RouteLookup, Snapshot};
use gk_core::{clock, db, metrics, snapshot};
use gk_policy::compile::CompiledBundle;
use gk_policy::conditions::{action_matches, principal_matches, resource_matches, tenant_matches};
use gk_policy::engine::{evaluate, Decision, Request};
use gk_policy::reload::CompiledPolicy;
use serde::Serialize;
use std::collections::BTreeMap;

const TOKEN_SQL: &str = "SELECT tenant, sub, scopes, exp, revoked FROM gk.tokens WHERE jti = $1";
const RECORD_SQL: &str = "SELECT method, path, actor, status, code, decided_by, at::text FROM audit.access \
    WHERE correlation_id = $1 ORDER BY id DESC LIMIT 1";

/// The credential a request is explained for.
#[derive(Debug, Clone)]
pub struct Credential {
    pub principal: Principal,
    /// A token's path prefix (`pfx`), when it has one.
    pub prefix: Option<String>,
    /// Where it came from: `snapshot`, `gk.tokens`, `query`.
    pub source: &'static str,
    /// A refusal the auth slot gives before any route rule (a revoked or expired token).
    pub refused: Option<&'static str>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Step {
    pub slot: &'static str,
    /// `pass`, `refuse` or `skip`.
    pub result: &'static str,
    pub detail: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct RuleTrace {
    /// `<layer>/<name>:<id>`, as decisions name rules.
    pub rule: String,
    pub effect: &'static str,
    pub matched: bool,
    /// The conditions it misses: `principals`, `scopes`, `tenants`, `actions`, `resources`.
    pub missed: Vec<&'static str>,
}

#[derive(Debug, Clone, Serialize)]
pub struct BundleTrace {
    /// `<layer>/<name>@<version>`, as access records name bundles.
    pub bundle: String,
    /// A route bundle applies only to the routes it lists.
    pub applies: bool,
    pub rules: Vec<RuleTrace>,
}

#[derive(Debug, Clone, Serialize)]
pub struct LayerTrace {
    pub layer: &'static str,
    /// `allow`, `deny`, or `None` (no rule of the layer matched: the next layer decides).
    pub verdict: Option<&'static str>,
    pub bundles: Vec<BundleTrace>,
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct Answer {
    /// Forwarded to the upstream (which then answers), or refused by the gateway.
    pub forwarded: bool,
    /// The gateway's status for a refusal (from the taxonomy).
    pub status: Option<u16>,
    pub code: Option<String>,
    /// The deciding bundle, `<layer>/<name>@<version>` (what the access record keeps).
    pub decided_by: Option<String>,
    /// The deciding rule, `<layer>/<name>:<id>` (what the access record does not keep).
    pub rule: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Recorded {
    pub correlation_id: String,
    pub at: String,
    pub status: i32,
    pub code: Option<String>,
    pub decided_by: Option<String>,
    /// Whether today's snapshot decides by the same bundle and version as the record says.
    pub same_bundle: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct Explanation {
    pub generation: u64,
    pub method: String,
    pub path: String,
    pub credential: BTreeMap<&'static str, serde_json::Value>,
    pub route: Option<BTreeMap<&'static str, serde_json::Value>>,
    pub steps: Vec<Step>,
    pub layers: Vec<LayerTrace>,
    /// The engine's decision, as it reports it (`None` when policy did not run).
    pub decision: Option<String>,
    /// Whether the per-rule trace reaches the engine's decision (`None` when policy did not run).
    pub trace_agrees: Option<bool>,
    pub answer: Answer,
    pub recorded: Option<Recorded>,
}

fn status_of(snap: &Snapshot, code: &str) -> Option<u16> {
    snap.rows.taxonomy.codes.get(code).map(|e| e.status)
}

fn refuse(snap: &Snapshot, code: &'static str) -> Answer {
    Answer { forwarded: false, status: status_of(snap, code), code: Some(code.to_string()), decided_by: None, rule: None }
}

fn forward() -> Answer {
    Answer { forwarded: true, status: None, code: None, decided_by: None, rule: None }
}

fn step(slot: &'static str, result: &'static str, detail: impl Into<String>) -> Step {
    Step { slot, result, detail: detail.into() }
}

fn credential_view(c: &Credential) -> BTreeMap<&'static str, serde_json::Value> {
    let p = &c.principal;
    let mut out = BTreeMap::new();
    out.insert("id", p.id().into());
    out.insert("kind", p.kind().into());
    out.insert("label", p.label().into());
    out.insert("tenant", p.tenant().into());
    out.insert("scopes", p.scopes().to_vec().into());
    out.insert("prefix", c.prefix.clone().into());
    out.insert("source", c.source.into());
    out
}

/// What the gateway answers `method path` for `cred` on `snap` with the compiled `layers`.
pub fn explain(snap: &Snapshot, layers: &[(&'static str, Vec<CompiledBundle>)], cred: &Credential, method: &str, path: &str) -> Explanation {
    let mut out = Explanation {
        generation: snap.generation,
        method: method.to_string(),
        path: path.to_string(),
        credential: credential_view(cred),
        route: None,
        steps: Vec::new(),
        layers: Vec::new(),
        decision: None,
        trace_agrees: None,
        answer: forward(),
        recorded: None,
    };
    // normalize: the gateway's own routes first, then the snapshot's.
    let (route, resource_tenant, local) = match crate::router::local_def(path, method) {
        Some(def) => (std::sync::Arc::new(def), None, true),
        None => match snap.lookup(path, method) {
            RouteLookup::Found { route, resource_tenant } => (route, resource_tenant, false),
            RouteLookup::MethodNotAllowed => {
                out.steps.push(step("normalize", "refuse", format!("a route matches {} but takes no {}", path, method)));
                out.answer = refuse(snap, "method_not_allowed");
                return out;
            }
            RouteLookup::NotFound => {
                out.steps.push(step("normalize", "refuse", format!("no route matches {}", path)));
                out.answer = refuse(snap, "route_not_found");
                return out;
            }
        },
    };
    let mut view = BTreeMap::new();
    view.insert("id", route.id.clone().into());
    view.insert("tier", route.tier.as_str().into());
    view.insert("auth", serde_json::to_value(&route.auth).unwrap_or_default());
    view.insert("scope", route.scope.clone().into());
    view.insert("resource_tenant", resource_tenant.clone().into());
    view.insert("local", local.into());
    out.route = Some(view);
    out.steps.push(step("normalize", "pass", format!("route {} (tier {}){}", route.id, route.tier.as_str(), if local { ", the gateway's own" } else { "" })));

    // auth
    if route.auth.is_empty() {
        out.steps.push(step("auth", "skip", "the route takes no credential; policy does not govern it"));
        return out;
    }
    let p = &cred.principal;
    let accepted = AuthKind::of_kind(p.kind()).map(|k| route.auth.contains(&k)).unwrap_or(false);
    if !accepted {
        out.steps.push(step("auth", "refuse", format!("the route takes {:?}, not a {}", route.auth, p.kind())));
        out.answer = refuse(snap, "credential_not_accepted");
        return out;
    }
    if let Some(code) = cred.refused {
        out.steps.push(step("auth", "refuse", format!("{} ({})", code, cred.source)));
        out.answer = refuse(snap, code);
        return out;
    }
    if let Some(prefix) = cred.prefix.as_deref().filter(|pfx| !path.starts_with(pfx)) {
        out.steps.push(step("auth", "refuse", format!("token limited to {}", prefix)));
        out.answer = refuse(snap, "path_not_allowed");
        return out;
    }
    out.steps.push(step("auth", "pass", format!("{} accepted", p.id())));

    // tenant
    match snap.rows.tenants.get(p.tenant()) {
        Some(t) => out.steps.push(step("tenant", "pass", format!("{} on plan {}", t.id, t.plan))),
        None => {
            out.steps.push(step("tenant", "refuse", format!("tenant {} is not in the snapshot", p.tenant())));
            out.answer = refuse(snap, "tenant_unknown");
            return out;
        }
    }
    out.steps.push(step("limits", "skip", "not consulted: explaining admits nothing"));

    // policy
    if local {
        out.steps.push(step("policy", "skip", "the gateway's own routes are not governed by policy"));
        return out;
    }
    if let Some(scope) = &route.scope {
        if !p.has_scope(scope) {
            out.steps.push(step("policy", "refuse", format!("route {} needs {}", route.id, scope)));
            out.answer = refuse(snap, "scope_missing");
            return out;
        }
    }
    let resource_tenant = resource_tenant.unwrap_or_else(|| p.tenant().to_string());
    let request = Request { principal: p, method, path, route_id: &route.id, resource_tenant: &resource_tenant };
    out.layers = trace(layers, &request);
    let decision = evaluate(layers, &request);
    out.decision = Some(format!("{:?}", decision));
    let traced = out.layers.iter().find(|l| l.verdict.is_some()).map(|l| (l.layer, l.verdict));
    let (answer, agrees) = match decision {
        Decision::Allow { layer, bundle, rule } => {
            out.steps.push(step("policy", "pass", format!("allowed by {} ({})", rule, bundle)));
            let agrees = traced == Some((layer, Some("allow")));
            (Answer { decided_by: Some(bundle), rule: Some(rule), ..forward() }, agrees)
        }
        Decision::Deny { layer, bundle, rule } => {
            out.steps.push(step("policy", "refuse", format!("denied by {} ({})", rule, bundle)));
            let agrees = traced == Some((layer, Some("deny")));
            (Answer { decided_by: Some(bundle), rule: Some(rule), ..refuse(snap, "policy_denied") }, agrees)
        }
        Decision::NoDecision => {
            out.steps.push(step("policy", "refuse", "no layer decided"));
            (refuse(snap, "policy_denied"), traced.is_none())
        }
        #[allow(unreachable_patterns)]
        other => {
            out.steps.push(step("policy", "refuse", format!("not evaluated: {:?}", other)));
            (Answer { forwarded: false, status: None, code: None, decided_by: None, rule: None }, false)
        }
    };
    out.answer = answer;
    out.trace_agrees = Some(agrees);
    out
}

/// Every rule of every bundle in force against the request, layer by layer, with what each misses.
/// A layer's verdict follows ADR 0003: a matching deny beats a matching allow inside it.
pub fn trace(layers: &[(&'static str, Vec<CompiledBundle>)], req: &Request<'_>) -> Vec<LayerTrace> {
    let kind = req.principal.kind();
    let label = req.principal.label();
    let own = req.principal.tenant();
    let mut out = Vec::new();
    for (layer, bundles) in layers {
        let mut verdict = None;
        let mut traced = Vec::new();
        for b in bundles {
            let applies = *layer != "route" || b.routes.iter().any(|r| r == req.route_id);
            let mut rules = Vec::new();
            for r in &b.rules {
                let mut missed = Vec::new();
                if !r.principals.iter().any(|p| principal_matches(p, kind, &label)) {
                    missed.push("principals");
                }
                if !r.scopes.iter().all(|s| req.principal.has_scope(s)) {
                    missed.push("scopes");
                }
                if !(r.tenants.is_empty() || r.tenants.iter().any(|t| tenant_matches(t, req.resource_tenant, own))) {
                    missed.push("tenants");
                }
                if !(r.actions.is_empty() || r.actions.iter().any(|a| action_matches(a, req.method))) {
                    missed.push("actions");
                }
                if !r.resources.iter().any(|res| resource_matches(res, req.path)) {
                    missed.push("resources");
                }
                let matched = applies && missed.is_empty();
                if matched {
                    verdict = match (verdict, r.allow) {
                        (Some("deny"), _) | (_, false) => Some("deny"),
                        _ => Some("allow"),
                    };
                }
                rules.push(RuleTrace { rule: format!("{}/{}:{}", b.layer, b.name, r.id), effect: if r.allow { "allow" } else { "deny" }, matched, missed });
            }
            traced.push(BundleTrace { bundle: format!("{}/{}@{}", b.layer, b.name, b.version), applies, rules });
        }
        out.push(LayerTrace { layer: *layer, verdict, bundles: traced });
    }
    out
}

fn authorized(h: &HeaderMap) -> Result<(), AppError> {
    let want = std::env::var("GK_ADMIN_TOKEN").unwrap_or_default();
    let got = h.get("x-gk-admin-token").and_then(|v| v.to_str().ok()).unwrap_or("");
    if want.is_empty() || got != want {
        return Err(AppError::new("admin_unauthorized", "explain"));
    }
    Ok(())
}

fn bad(why: impl Into<String>) -> AppError {
    AppError::new("bad_request", "explain").detail(why)
}

fn internal(e: tokio_postgres::Error) -> AppError {
    AppError::new("internal", "explain").detail(format!("database: {}", e))
}

/// The credential from `kind`, `tenant`, `scopes`, `name`/`jti`, `prefix`.
pub fn described(q: &BTreeMap<String, String>) -> Result<Credential, String> {
    let kind = q.get("kind").map(String::as_str).ok_or("name the credential: actor=..., or kind=token|key with tenant and scopes")?;
    let tenant = q.get("tenant").filter(|t| !t.is_empty()).ok_or("a described credential names its tenant")?.clone();
    let scopes: Vec<String> = q.get("scopes").map(|s| s.split(',').map(str::trim).filter(|s| !s.is_empty()).map(String::from).collect()).unwrap_or_default();
    let prefix = q.get("prefix").filter(|p| !p.is_empty()).cloned();
    let principal = match kind {
        "token" => Principal::Token(Claims {
            jti: q.get("jti").cloned().unwrap_or_else(|| "explain".to_string()),
            ten: tenant,
            sub: "explain".to_string(),
            scp: scopes,
            exp: i64::MAX,
            pfx: prefix.clone(),
            par: None,
        }),
        "key" => {
            if prefix.is_some() {
                return Err("an API key has no path prefix".into());
            }
            Principal::Key { tenant, name: q.get("name").cloned().unwrap_or_else(|| "explain".to_string()), scopes }
        }
        other => return Err(format!("kind \"{}\": explain takes token or key", other)),
    };
    Ok(Credential { principal, prefix, source: "query", refused: None })
}

/// An API key of the snapshot by `<tenant>/<name>`. Keys rotated under one name may differ in
/// scopes; explain takes the first and says how many there are.
pub fn key_of(snap: &Snapshot, tenant: &str, name: &str) -> Result<(Credential, usize), String> {
    let mut found = snap.rows.api_keys.values().filter(|k| k.tenant == tenant && k.name == name);
    let Some(first) = found.next() else {
        return Err(format!("no API key {}/{} in the snapshot (revoked keys are not loaded)", tenant, name));
    };
    let more = found.count();
    let principal = Principal::Key { tenant: first.tenant.clone(), name: first.name.clone(), scopes: first.scopes.clone() };
    Ok((Credential { principal, prefix: None, source: "snapshot", refused: None }, 1 + more))
}

async fn token_of(client: &tokio_postgres::Client, jti: &str) -> Result<Credential, AppError> {
    let rows = client.query(TOKEN_SQL, &[&jti]).await.map_err(internal)?;
    let Some(r) = rows.first() else {
        return Err(bad(format!("no root token {} in gk.tokens (children carry their claims: describe one with kind=token)", jti)));
    };
    let (tenant, sub, scopes, exp, revoked): (String, String, Vec<String>, i64, bool) = (r.get(0), r.get(1), r.get(2), r.get(3), r.get(4));
    let refused = if revoked || snapshot::current().rows.revoked.contains(jti) {
        Some("token_revoked")
    } else if exp <= clock::now().as_secs() {
        Some("token_expired")
    } else {
        None
    };
    let claims = Claims { jti: jti.to_string(), ten: tenant, sub, scp: scopes, exp, pfx: None, par: None };
    Ok(Credential { principal: Principal::Token(claims), prefix: None, source: "gk.tokens", refused })
}

/// The credential an access record's `actor` names: `token:<jti>` (a child's actor may add
/// `/<label>`), or `key:<tenant>/<name>`.
async fn actor(snap: &Snapshot, client: &mut Option<tokio_postgres::Client>, actor: &str) -> Result<Credential, AppError> {
    if let Some(rest) = actor.strip_prefix("key:") {
        let (tenant, name) = rest.split_once('/').ok_or_else(|| bad("a key actor is key:<tenant>/<name>"))?;
        return key_of(snap, tenant, name).map(|(c, _)| c).map_err(bad);
    }
    if let Some(rest) = actor.strip_prefix("token:") {
        let jti = rest.split('/').next().unwrap_or(rest);
        if client.is_none() {
            *client = Some(db::connect().await.map_err(internal)?);
        }
        let Some(c) = client.as_ref() else {
            return Err(AppError::new("internal", "explain"));
        };
        return token_of(c, jti).await;
    }
    Err(bad(format!("actor \"{}\": explain takes token:<jti> or key:<tenant>/<name>", actor)))
}

/// `GET /admin/explain`.
pub async fn handler(h: HeaderMap, uri: Uri) -> Response {
    if let Err(e) = authorized(&h) {
        return e.into_response();
    }
    match run(&uri).await {
        Ok(x) => {
            let answer = if x.answer.forwarded { "forward" } else { "refuse" };
            if let Some(c) = metrics::counter("gk_explain_requests_total", &[("answer", answer)]) {
                c.inc();
            }
            Json(x).into_response()
        }
        Err(e) => e.into_response(),
    }
}

async fn run(uri: &Uri) -> Result<Explanation, AppError> {
    let Query(q) = Query::<BTreeMap<String, String>>::try_from_uri(uri).map_err(|e| bad(e.to_string()))?;
    let snap = snapshot::current();
    let policy = snap.part::<CompiledPolicy>("policy").unwrap_or_default();
    let mut client = None;
    if let Some(id) = q.get("correlation_id") {
        if q.keys().any(|k| k != "correlation_id") {
            return Err(bad("a replay takes correlation_id alone: the record gives the method, path and actor"));
        }
        let conn = db::connect().await.map_err(internal)?;
        let rows = conn.query(RECORD_SQL, &[id]).await.map_err(internal)?;
        let Some(r) = rows.first() else {
            return Err(bad(format!("no access record with correlation id {}", id)));
        };
        let (method, path, who, status, code, decided_by, at): (String, Option<String>, Option<String>, i32, Option<String>, Option<String>, String) =
            (r.get(0), r.get(1), r.get(2), r.get(3), r.get(4), r.get(5), r.get(6));
        let Some(path) = path.filter(|p| !p.is_empty()) else {
            return Err(bad(format!("the record has no canonical path: refused before routing ({})", code.unwrap_or_default())));
        };
        let Some(who) = who else {
            return Err(bad(format!("the record has no actor: refused before authentication ({})", code.unwrap_or_default())));
        };
        client = Some(conn);
        let cred = actor(&snap, &mut client, &who).await?;
        let mut x = explain(&snap, &policy.layers, &cred, &method, &path);
        let same_bundle = decided_by == x.answer.decided_by;
        x.recorded = Some(Recorded { correlation_id: id.clone(), at, status, code, decided_by, same_bundle });
        return Ok(x);
    }
    let path = q.get("path").filter(|p| p.starts_with('/')).ok_or_else(|| bad("path: the canonical path, starting with /"))?;
    if path.contains('?') {
        return Err(bad("path: without the query; explain decides on the canonical path"));
    }
    let method = q.get("method").map(|m| m.to_ascii_uppercase()).unwrap_or_else(|| "GET".to_string());
    let cred = match q.get("actor") {
        Some(a) => actor(&snap, &mut client, a).await?,
        None => described(&q).map_err(bad)?,
    };
    Ok(explain(&snap, &policy.layers, &cred, &method, path))
}

#[cfg(test)]
mod tests {
    use super::*;
    use gk_core::config::{ApiKeyRow, ConfigRows, RouteDef, Tenant};
    use gk_policy::compile::compile;
    use gk_policy::dsl;

    const ROUTES: &str = r#"
        [[route]]
        id = "orders"
        prefix = "/t/{tenant}/orders"
        upstream = "orders-svc"
        tier = "standard"
        methods = ["GET"]
        auth = ["token", "key"]
        tenant_from = "path"

        [[route]]
        id = "orders-write"
        prefix = "/t/{tenant}/orders"
        upstream = "orders-svc"
        tier = "standard"
        methods = ["POST"]
        auth = ["token"]
        tenant_from = "path"
        scope = "orders:write"

        [[route]]
        id = "status"
        prefix = "/status"
        upstream = "admin-svc"
        tier = "public"
        methods = ["GET"]
        auth = []
    "#;

    const ISOLATION: &str = r#"
        layer = "tenant"
        name = "isolation"
        version = 2
        [[rule]]
        id = "deny-other-tenants"
        effect = "deny"
        principals = ["token:*", "key:*"]
        tenants = ["$other"]
        resources = ["/t/**"]
    "#;

    const ORDERS: &str = r#"
        layer = "route"
        name = "orders"
        version = 1
        routes = ["orders", "orders-write"]
        [[rule]]
        id = "orders-read"
        effect = "allow"
        principals = ["token:*", "key:*"]
        scopes = ["orders:read"]
        tenants = ["*"]
        actions = ["GET"]
        resources = ["/t/*/orders/**"]
        [[rule]]
        id = "orders-write"
        effect = "allow"
        principals = ["token:*"]
        scopes = ["orders:write"]
        tenants = ["*"]
        actions = ["POST"]
        resources = ["/t/*/orders/**"]
    "#;

    #[derive(serde::Deserialize)]
    struct RoutesFile {
        route: Vec<RouteDef>,
    }

    fn snap() -> Snapshot {
        let routes: RoutesFile = match toml::from_str(ROUTES) {
            Ok(r) => r,
            Err(e) => panic!("{}", e),
        };
        let mut rows = ConfigRows::default();
        rows.routes = routes.route;
        for s in ["orders:read", "orders:write"] {
            rows.scopes.insert(s.to_string());
        }
        for (t, plan) in [("t-devco", "pro"), ("t-devlab", "basic")] {
            rows.tenants.insert(t.to_string(), Tenant { id: t.to_string(), plan: plan.to_string() });
        }
        rows.api_keys.insert("h1".into(), ApiKeyRow { tenant: "t-devco".into(), name: "sync".into(), scopes: vec!["orders:read".into()] });
        Snapshot::from_rows(7, rows)
    }

    fn layers(s: &Snapshot) -> Vec<(&'static str, Vec<CompiledBundle>)> {
        let c = |src: &str| match dsl::parse(src).and_then(|b| compile(&b, s)) {
            Ok(b) => b,
            Err(e) => panic!("{}", e),
        };
        vec![("platform", vec![]), ("tenant", vec![c(ISOLATION)]), ("route", vec![c(ORDERS)])]
    }

    fn token(tenant: &str, scopes: &[&str]) -> Credential {
        let joined = scopes.join(",");
        let q: BTreeMap<String, String> = [("kind", "token"), ("tenant", tenant), ("scopes", joined.as_str()), ("jti", "j-1")].iter().map(|(k, v)| (k.to_string(), v.to_string())).collect();
        match described(&q) {
            Ok(c) => c,
            Err(e) => panic!("{}", e),
        }
    }

    #[test]
    fn an_allowed_read_names_bundle_and_rule() {
        let s = snap();
        let x = explain(&s, &layers(&s), &token("t-devco", &["orders:read"]), "GET", "/t/t-devco/orders/42");
        assert!(x.answer.forwarded);
        assert_eq!(x.answer.decided_by.as_deref(), Some("route/orders@1"));
        assert_eq!(x.answer.rule.as_deref(), Some("route/orders:orders-read"));
        assert_eq!(x.trace_agrees, Some(true));
        assert_eq!(x.layers[1].verdict, None, "the tenant layer passes an own-tenant read on");
        assert_eq!(x.layers[1].bundles[0].rules[0].missed, vec!["tenants"]);
        let slots: Vec<_> = x.steps.iter().map(|s| (s.slot, s.result)).collect();
        assert_eq!(slots, vec![("normalize", "pass"), ("auth", "pass"), ("tenant", "pass"), ("limits", "skip"), ("policy", "pass")]);
    }

    #[test]
    fn a_cross_tenant_read_is_denied_by_the_tenant_layer() {
        let s = snap();
        let x = explain(&s, &layers(&s), &token("t-devco", &["orders:read"]), "GET", "/t/t-devlab/orders/1");
        assert!(!x.answer.forwarded);
        assert_eq!(x.answer.code.as_deref(), Some("policy_denied"));
        assert_eq!(x.answer.decided_by.as_deref(), Some("tenant/isolation@2"));
        assert_eq!(x.answer.rule.as_deref(), Some("tenant/isolation:deny-other-tenants"));
        assert_eq!(x.trace_agrees, Some(true));
        assert_eq!(x.layers[1].verdict, Some("deny"));
        assert_eq!(x.layers[2].verdict, Some("allow"), "the route layer would allow; it is never reached");
    }

    #[test]
    fn no_decision_is_a_deny_and_the_misses_say_why() {
        let s = snap();
        let x = explain(&s, &layers(&s), &token("t-devco", &[]), "GET", "/t/t-devco/orders/1");
        assert_eq!(x.answer.code.as_deref(), Some("policy_denied"));
        assert_eq!(x.answer.decided_by, None);
        assert_eq!(x.trace_agrees, Some(true));
        let read = &x.layers[2].bundles[0].rules[0];
        assert_eq!((read.rule.as_str(), read.missed.clone()), ("route/orders:orders-read", vec!["scopes"]));
    }

    #[test]
    fn checks_before_policy_refuse_in_slot_order() {
        let s = snap();
        let l = layers(&s);
        let x = explain(&s, &l, &token("t-devco", &["orders:read"]), "POST", "/t/t-devco/orders");
        assert_eq!(x.answer.code.as_deref(), Some("scope_missing"));
        assert!(x.layers.is_empty(), "policy layers never run without the route's scope");
        let (key, n) = match key_of(&s, "t-devco", "sync") {
            Ok(k) => k,
            Err(e) => panic!("{}", e),
        };
        assert_eq!(n, 1);
        assert_eq!(explain(&s, &l, &key, "POST", "/t/t-devco/orders").answer.code.as_deref(), Some("credential_not_accepted"));
        assert!(key_of(&s, "t-devco", "gone").is_err());
        assert_eq!(explain(&s, &l, &token("t-nowhere", &["orders:read"]), "GET", "/t/t-devco/orders").answer.code.as_deref(), Some("tenant_unknown"));
        assert_eq!(explain(&s, &l, &token("t-devco", &[]), "DELETE", "/t/t-devco/orders").answer.code.as_deref(), Some("method_not_allowed"));
        assert_eq!(explain(&s, &l, &token("t-devco", &[]), "GET", "/nowhere").answer.code.as_deref(), Some("route_not_found"));
        let open = explain(&s, &l, &token("t-devco", &[]), "GET", "/status");
        assert!(open.answer.forwarded && open.decision.is_none());
    }

    #[test]
    fn a_prefix_and_a_revocation_refuse_in_auth() {
        let s = snap();
        let l = layers(&s);
        let mut q: BTreeMap<String, String> = BTreeMap::new();
        for (k, v) in [("kind", "token"), ("tenant", "t-devco"), ("scopes", "orders:read"), ("prefix", "/t/t-devco/orders/7")] {
            q.insert(k.into(), v.into());
        }
        let limited = match described(&q) {
            Ok(c) => c,
            Err(e) => panic!("{}", e),
        };
        assert_eq!(explain(&s, &l, &limited, "GET", "/t/t-devco/orders/8").answer.code.as_deref(), Some("path_not_allowed"));
        assert!(explain(&s, &l, &limited, "GET", "/t/t-devco/orders/7/lines").answer.forwarded);
        let revoked = Credential { refused: Some("token_revoked"), ..token("t-devco", &["orders:read"]) };
        assert_eq!(explain(&s, &l, &revoked, "GET", "/t/t-devco/orders/7").answer.code.as_deref(), Some("token_revoked"));
    }

    #[test]
    fn described_credentials_are_checked() {
        let q = |pairs: &[(&str, &str)]| pairs.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect::<BTreeMap<_, _>>();
        assert!(described(&q(&[("kind", "token")])).is_err());
        assert!(described(&q(&[("kind", "basic"), ("tenant", "t-devco")])).is_err());
        assert!(described(&q(&[("kind", "key"), ("tenant", "t-devco"), ("prefix", "/t")])).is_err());
        match described(&q(&[("kind", "key"), ("tenant", "t-devco"), ("name", "sync"), ("scopes", "a, b,,")])) {
            Ok(c) => {
                assert_eq!(c.principal.id(), "key:t-devco/sync");
                assert_eq!(c.principal.scopes(), &["a".to_string(), "b".to_string()]);
            }
            Err(e) => panic!("{}", e),
        }
    }
}
