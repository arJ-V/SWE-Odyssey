//! Evaluation: platform, tenant, route. Inside a layer a matching deny beats a matching allow; the
//! first layer that reaches a decision ends evaluation; no decision anywhere is a deny.
use crate::compile::CompiledBundle;
use crate::conditions::{principal_matches, resource_matches, tenant_matches};
use gk_auth::Principal;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Decision {
    Allow { layer: &'static str, rule: String },
    Deny { layer: &'static str, rule: String },
    NoDecision,
}

pub struct Request<'a> {
    pub principal: &'a Principal,
    pub method: &'a str,
    pub path: &'a str,
    pub resource_tenant: &'a str,
}

pub fn evaluate(layers: &[(&'static str, Vec<CompiledBundle>)], req: &Request<'_>) -> Decision {
    let kind = req.principal.kind();
    let label = req.principal.label();
    let own = req.principal.tenant().unwrap_or("");
    for (layer, bundles) in layers {
        let mut allow = None;
        let mut deny = None;
        for b in bundles {
            for r in &b.rules {
                let p = r.principals.iter().any(|p| principal_matches(p, kind, &label));
                let s = r.scopes.iter().all(|s| req.principal.scopes().iter().any(|h| h == s));
                let t = r.tenants.is_empty() || r.tenants.iter().any(|t| tenant_matches(t, req.resource_tenant, own));
                let a = r.actions.is_empty() || r.actions.iter().any(|a| a == req.method || a == "*");
                let x = r.resources.iter().any(|res| resource_matches(res, req.path));
                if p && s && t && a && x {
                    if r.allow {
                        allow.get_or_insert_with(|| r.id.clone());
                    } else {
                        deny.get_or_insert_with(|| r.id.clone());
                    }
                }
            }
        }
        if let Some(rule) = deny {
            return Decision::Deny { layer, rule };
        }
        if let Some(rule) = allow {
            return Decision::Allow { layer, rule };
        }
    }
    Decision::NoDecision
}
