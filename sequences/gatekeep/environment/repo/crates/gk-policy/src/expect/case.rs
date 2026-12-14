//! One case through the slots that decide before an upstream sees a request: the route, the
//! route's credential kinds, a write route's scope, then the layers (ADR 0001's order; the auth
//! and policy slots of gk-gateway).
use super::suite::{CaseSpec, CredentialSpec, Expect, Kind, Suite};
use super::tree::Tree;
use super::Problem;
use crate::engine::{evaluate, Decision, Request};
use gk_auth::token::Claims;
use gk_auth::Principal;
use gk_core::ext::AuthKind;
use gk_core::snapshot::RouteLookup;

/// What the gateway answers a case.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Outcome {
    /// Forwarded upstream. `rule` is the allowing rule (`<layer>/<name>:<id>`), `None` on a route
    /// that takes no credential (policy does not govern it).
    Allowed { route: String, rule: Option<String>, bundle: Option<String> },
    /// Refused with `code`. A policy refusal names the denying rule, or none when no layer decided.
    Refused { route: String, code: &'static str, rule: Option<String>, bundle: Option<String> },
}

impl Outcome {
    pub fn allowed(&self) -> bool {
        matches!(self, Outcome::Allowed { .. })
    }

    pub fn route(&self) -> &str {
        match self {
            Outcome::Allowed { route, .. } | Outcome::Refused { route, .. } => route,
        }
    }

    pub fn rule(&self) -> Option<&str> {
        match self {
            Outcome::Allowed { rule, .. } | Outcome::Refused { rule, .. } => rule.as_deref(),
        }
    }

    /// The deciding bundle with its version (`route/bulk@1`), as access records keep it.
    pub fn bundle(&self) -> Option<&str> {
        match self {
            Outcome::Allowed { bundle, .. } | Outcome::Refused { bundle, .. } => bundle.as_deref(),
        }
    }

    pub fn code(&self) -> Option<&'static str> {
        match self {
            Outcome::Allowed { .. } => None,
            Outcome::Refused { code, .. } => Some(code),
        }
    }

    /// `allow by route/bulk:bulk-export (route files-bulk)`, `deny policy_denied, no rule decides
    /// (route orders-write)`.
    pub fn describe(&self) -> String {
        match self {
            Outcome::Allowed { route, rule: Some(r), .. } => format!("allow by {} (route {})", r, route),
            Outcome::Allowed { route, rule: None, .. } => format!("allow, no policy (route {} takes no credential)", route),
            Outcome::Refused { route, code, rule: Some(r), .. } => format!("deny {} by {} (route {})", code, r, route),
            Outcome::Refused { route, code: "policy_denied", rule: None, .. } => format!("deny policy_denied, no rule decides (route {})", route),
            Outcome::Refused { route, code, .. } => format!("deny {} (route {})", code, route),
        }
    }
}

#[derive(Debug, Clone)]
pub struct CaseResult {
    pub suite: String,
    pub case: String,
    pub credential: String,
    pub method: String,
    pub path: String,
    pub outcome: Outcome,
    /// Why the outcome is not the expected one; empty when the case passes.
    pub mismatches: Vec<String>,
}

impl CaseResult {
    pub fn passed(&self) -> bool {
        self.mismatches.is_empty()
    }
}

/// The principal a suite's credential stands for: what the auth slot would make of a verified
/// credential with these claims. Nothing is signed or verified; tokens never expire here.
pub fn principal(name: &str, c: &CredentialSpec) -> Principal {
    match c.kind {
        Kind::Root => Principal::Token(Claims {
            jti: c.jti.clone().unwrap_or_else(|| format!("policy-test-{}", name)),
            ten: c.tenant.clone(),
            sub: c.sub.clone().unwrap_or_else(|| name.to_string()),
            scp: c.scopes.clone(),
            exp: i64::MAX,
            pfx: None,
            par: None,
        }),
        Kind::Key => Principal::Key { tenant: c.tenant.clone(), name: c.name.clone().unwrap_or_else(|| name.to_string()), scopes: c.scopes.clone() },
    }
}

/// What the gateway answers `principal` for `method path`; Err when no route takes the request (a
/// problem in the case, not an answer: 404 and 405 come before any credential is read).
pub fn decide(tree: &Tree, principal: &Principal, method: &str, path: &str) -> Result<Outcome, String> {
    let (route, resource_tenant) = match tree.routes.lookup(path, method) {
        RouteLookup::Found { route, resource_tenant } => (route, resource_tenant),
        RouteLookup::MethodNotAllowed => return Err(format!("no route takes {} {} (another method's route does)", method, path)),
        RouteLookup::NotFound => return Err(format!("no route in gateway/routes.toml matches {}", path)),
    };
    let id = route.id.clone();
    if route.auth.is_empty() {
        return Ok(Outcome::Allowed { route: id, rule: None, bundle: None });
    }
    let accepted = AuthKind::of_kind(principal.kind()).map(|k| route.auth.contains(&k)).unwrap_or(false);
    if !accepted {
        return Ok(Outcome::Refused { route: id, code: "credential_not_accepted", rule: None, bundle: None });
    }
    if let Some(scope) = &route.scope {
        if !principal.has_scope(scope) {
            return Ok(Outcome::Refused { route: id, code: "scope_missing", rule: None, bundle: None });
        }
    }
    let resource_tenant = resource_tenant.unwrap_or_else(|| principal.tenant().to_string());
    let request = Request { principal, method, path, route_id: &id, resource_tenant: &resource_tenant };
    Ok(match evaluate(&tree.layers, &request) {
        Decision::Allow { bundle, rule, .. } => Outcome::Allowed { route: id, rule: Some(rule), bundle: Some(bundle) },
        Decision::Deny { bundle, rule, .. } => Outcome::Refused { route: id, code: "policy_denied", rule: Some(rule), bundle: Some(bundle) },
        _ => Outcome::Refused { route: id, code: "policy_denied", rule: None, bundle: None },
    })
}

/// Run one case of `suite`.
pub fn run_case(tree: &Tree, suite: &Suite, case: &CaseSpec) -> Result<CaseResult, Problem> {
    let place = suite.place(case);
    let Some(spec) = suite.credentials.get(&case.credential) else {
        return Err(Problem::new(&place, format!("credential \"{}\" is not defined", case.credential)));
    };
    let p = principal(&case.credential, spec);
    let outcome = decide(tree, &p, &case.method, &case.path).map_err(|why| Problem::new(&place, why))?;
    let mut mismatches = Vec::new();
    match (&case.want, outcome.allowed()) {
        (Expect::Allow, false) => mismatches.push(format!("expected allow, got {}", outcome.describe())),
        (Expect::Deny, true) => mismatches.push(format!("expected deny, got {}", outcome.describe())),
        _ => {}
    }
    if mismatches.is_empty() {
        if let (Some(want), Some(got)) = (case.code.as_deref(), outcome.code()) {
            if want != got {
                mismatches.push(format!("expected deny {}, got {}", want, outcome.describe()));
            }
        }
        if let Some(want) = case.rule.as_deref() {
            let got = outcome.rule().unwrap_or("none");
            if want != got {
                mismatches.push(format!("expected the decision of {}, got {}", want, outcome.describe()));
            }
        }
    }
    if let Some(want) = case.rule.as_deref().filter(|r| *r != "none") {
        if let Some((bundle, id)) = super::suite::parse_rule_ref(want) {
            match tree.newest(bundle) {
                None => mismatches.push(format!("names {}, which has no version under policies/", bundle)),
                Some(f) if !f.bundle.rule.iter().any(|r| r.id == id) => {
                    mismatches.push(format!("names {}, which {} v{} does not have", want, bundle, f.version))
                }
                Some(_) => {}
            }
        }
    }
    Ok(CaseResult {
        suite: suite.file.clone(),
        case: case.name.clone(),
        credential: case.credential.clone(),
        method: case.method.clone(),
        path: case.path.clone(),
        outcome,
        mismatches,
    })
}
