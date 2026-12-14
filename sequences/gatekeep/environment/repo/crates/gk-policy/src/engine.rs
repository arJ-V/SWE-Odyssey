//! Evaluation (ADR 0003). Layers run in order: platform, tenant, route. Inside a layer a matching
//! deny beats a matching allow. The first layer that reaches a decision ends evaluation; a layer
//! with no matching rule passes the request on. No decision anywhere is a deny. Route-layer
//! bundles apply only to the routes they list. A decision names the bundle that made it
//! (`<layer>/<name>@<version>`, what access records keep) and the rule (`<layer>/<name>:<id>`).
use crate::compile::CompiledBundle;
use crate::conditions::{action_matches, principal_matches, resource_matches, tenant_matches};
use gk_auth::Principal;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Decision {
    Allow { layer: &'static str, bundle: String, rule: String },
    Deny { layer: &'static str, bundle: String, rule: String },
    NoDecision,
}

pub struct Request<'a> {
    pub principal: &'a Principal,
    pub method: &'a str,
    pub path: &'a str,
    pub route_id: &'a str,
    /// The tenant whose data the request reads or writes: the route's `{tenant}`, or the
    /// credential's tenant on a route with no tenant in its path.
    pub resource_tenant: &'a str,
}

pub fn evaluate(layers: &[(&'static str, Vec<CompiledBundle>)], req: &Request<'_>) -> Decision {
    let kind = req.principal.kind();
    let label = req.principal.label();
    let own = req.principal.tenant();
    for (layer, bundles) in layers {
        let mut allow = None;
        let mut deny = None;
        for b in bundles {
            if *layer == "route" && !b.routes.iter().any(|r| r == req.route_id) {
                continue;
            }
            for r in &b.rules {
                let matched = r.principals.iter().any(|p| principal_matches(p, kind, &label))
                    && r.scopes.iter().all(|s| req.principal.has_scope(s))
                    && (r.tenants.is_empty() || r.tenants.iter().any(|t| tenant_matches(t, req.resource_tenant, own)))
                    && (r.actions.is_empty() || r.actions.iter().any(|a| action_matches(a, req.method)))
                    && r.resources.iter().any(|res| resource_matches(res, req.path));
                if !matched {
                    continue;
                }
                let hit = || (format!("{}/{}@{}", b.layer, b.name, b.version), format!("{}/{}:{}", b.layer, b.name, r.id));
                if r.allow {
                    allow.get_or_insert_with(hit);
                } else {
                    deny.get_or_insert_with(hit);
                }
            }
        }
        if let Some((bundle, rule)) = deny {
            return Decision::Deny { layer, bundle, rule };
        }
        if let Some((bundle, rule)) = allow {
            return Decision::Allow { layer, bundle, rule };
        }
    }
    Decision::NoDecision
}
