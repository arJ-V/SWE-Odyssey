//! The gateway's compiler (ADR 0003, "the second check"): each active bundle against the running
//! system. Unlike `gatectl check-policy`, which reads a file on its own, this knows which principal
//! kinds the auth slot produces, the scope catalog, the routes, and the versions deployed before.
use crate::conditions::pattern_reaches_route;
use crate::dsl::{self, Bundle, Effect};
use gk_auth::Principal;
use gk_core::snapshot::Snapshot;

#[derive(Debug, Clone)]
pub struct CompiledRule {
    pub id: String,
    pub allow: bool,
    pub principals: Vec<String>,
    pub scopes: Vec<String>,
    pub tenants: Vec<String>,
    pub actions: Vec<String>,
    pub resources: Vec<String>,
}

#[derive(Debug, Clone)]
pub struct CompiledBundle {
    pub layer: String,
    pub name: String,
    pub version: i32,
    pub routes: Vec<String>,
    pub rules: Vec<CompiledRule>,
}

impl CompiledBundle {
    /// A bundle that decides nothing.
    pub fn empty(layer: &str, name: &str, version: i32) -> CompiledBundle {
        CompiledBundle { layer: layer.to_string(), name: name.to_string(), version, routes: Vec::new(), rules: Vec::new() }
    }
}

pub fn compile(b: &Bundle, snap: &Snapshot) -> Result<CompiledBundle, String> {
    let at = format!("bundle {}/{} v{}", b.layer, b.name, b.version);
    for route in &b.routes {
        if !snap.routes.iter().any(|r| &r.id == route) {
            return Err(format!("{}: route \"{}\" does not exist", at, route));
        }
    }
    let mut rules = Vec::new();
    for r in &b.rule {
        let at = format!("{}: rule {}", at, r.id);
        for p in &r.principals {
            let kind = p.split(':').next().unwrap_or("");
            if !Principal::KINDS.contains(&kind) {
                return Err(format!("{}: principal kind \"{}\" is not produced by any credential", at, kind));
            }
        }
        for s in &r.scopes {
            if !snap.rows.scopes.contains(s) {
                return Err(format!("{}: scope \"{}\" is not in the scope catalog", at, s));
            }
        }
        for res in &r.resources {
            let reaches = snap
                .routes
                .iter()
                .filter(|route| b.layer != "route" || b.routes.iter().any(|id| id == &route.id))
                .any(|route| pattern_reaches_route(res, &route.prefix));
            if !reaches {
                return Err(format!("{}: resource \"{}\" matches no route", at, res));
            }
        }
        rules.push(CompiledRule {
            id: r.id.clone(),
            allow: r.effect == Effect::Allow,
            principals: r.principals.clone(),
            scopes: r.scopes.clone(),
            tenants: r.tenants.clone(),
            actions: r.actions.clone(),
            resources: r.resources.clone(),
        });
    }
    if let Some(previous) = b.supersedes {
        let Some(row) = snap.rows.bundles.iter().find(|row| row.layer == b.layer && row.name == b.name && row.version == previous) else {
            return Err(format!("{}: supersedes v{}, which was never deployed", at, previous));
        };
        let old = dsl::parse(&row.source).map_err(|e| format!("{}: superseded v{} does not parse: {}", at, previous, e))?;
        for rule in &old.rule {
            if !b.rule.iter().any(|r| r.id == rule.id) && !b.retires.iter().any(|x| x == &rule.id) {
                return Err(format!("{}: drops rule {} of v{} without listing it in retires", at, rule.id, previous));
            }
        }
    }
    Ok(CompiledBundle { layer: b.layer.clone(), name: b.name.clone(), version: b.version, routes: b.routes.clone(), rules })
}
