//! The gateway's compiler: a bundle against the running system (H3c).
use crate::dsl::{Bundle, Effect, Rule};
use gk_auth::Principal;
use gk_core::snapshot::{prefix_matches, Snapshot};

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
    pub rules: Vec<CompiledRule>,
}

pub fn compile(b: &Bundle, snap: &Snapshot, previous: Option<&CompiledBundle>) -> Result<CompiledBundle, String> {
    let mut rules = Vec::new();
    for r in &b.rule {
        check_rule(b, r, snap)?;
        rules.push(CompiledRule {
            id: r.id.clone(),
            allow: r.effect == Effect::Allow,
            principals: r.principals.clone(),
            scopes: r.scopes.clone(),
            tenants: r.tenants.clone(),
            actions: r.actions.iter().map(|a| a.to_ascii_uppercase()).collect(),
            resources: r.resources.clone(),
        });
    }
    if let Some(prev) = previous {
        if b.supersedes == Some(prev.version) {
            for old in &prev.rules {
                if !rules.iter().any(|r| r.id == old.id) && !b.retires.iter().any(|x| x == &old.id) {
                    return Err(format!("bundle {}/{} v{}: drops rule {} without retires", b.layer, b.name, b.version, old.id));
                }
            }
        }
    }
    Ok(CompiledBundle { layer: b.layer.clone(), name: b.name.clone(), version: b.version, rules })
}

fn check_rule(b: &Bundle, r: &Rule, snap: &Snapshot) -> Result<(), String> {
    let at = || format!("bundle {}/{} v{}: rule {}", b.layer, b.name, b.version, r.id);
    for p in &r.principals {
        let kind = p.split(':').next().unwrap_or("");
        if !Principal::KINDS.contains(&kind) {
            return Err(format!("{}: principal kind \"{}\" is not produced by any credential", at(), kind));
        }
    }
    for s in &r.scopes {
        if !snap.rows.scopes.iter().any(|c| c == s) {
            return Err(format!("{}: scope \"{}\" is not in the scope catalog", at(), s));
        }
    }
    for res in &r.resources {
        let probe = res.replace("**", "x").replace('*', "x");
        if !snap.routes.iter().any(|route| prefix_matches(&route.prefix, &probe)) {
            return Err(format!("{}: resource \"{}\" matches no route", at(), res));
        }
    }
    Ok(())
}
