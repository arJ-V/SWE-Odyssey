//! `gatectl audit-routes`: every route with its tier, credentials, tenant source, path policy,
//! limiters and the policy bundles that govern it; and the route attributes' rules (C7).
use crate::model::{self, LimitsFile, Route, RoutesFile, UpstreamsFile, AUTH_KINDS, LAYERS, ROUTE_ATTRS, TIERS};
use crate::rules::Finding;
use std::collections::BTreeMap;
use std::path::Path;

/// The newest version of each bundle under policies/: (layer, name) -> (version, routes).
fn bundles(repo: &Path) -> BTreeMap<(String, String), (i64, Vec<String>)> {
    let mut out: BTreeMap<(String, String), (i64, Vec<String>)> = BTreeMap::new();
    for (layer, name, version, rel) in model::bundle_files(repo) {
        let routes = std::fs::read_to_string(repo.join(&rel))
            .ok()
            .and_then(|t| toml::from_str::<toml::Table>(&t).ok())
            .and_then(|t| t.get("routes").and_then(|r| r.as_array().cloned()))
            .map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect())
            .unwrap_or_default();
        let e = out.entry((layer, name)).or_insert((0, Vec::new()));
        if version > e.0 {
            *e = (version, routes);
        }
    }
    out
}

pub fn findings(repo: &Path) -> Result<(RoutesFile, Vec<Finding>), String> {
    let text = model::read_text(repo, "gateway/routes.toml")?;
    let raw: toml::Table = toml::from_str(&text).map_err(|e| format!("gateway/routes.toml: {}", e.message()))?;
    let routes: RoutesFile = model::read(repo, "gateway/routes.toml")?;
    let upstreams: UpstreamsFile = model::read(repo, "gateway/upstreams.toml")?;
    let mut out = Vec::new();
    let fail = |out: &mut Vec<Finding>, id: &str, what: String| out.push(Finding::new("C7-routes", format!("gateway/routes.toml#{}", id), what));
    for k in raw.keys() {
        if k != "route" && k != "basic_fallback" {
            out.push(Finding::new("C7-routes", "gateway/routes.toml", format!("unknown setting \"{}\"", k)));
        }
    }
    if let Some(toml::Value::Array(list)) = raw.get("route") {
        for r in list.iter().filter_map(|r| r.as_table()) {
            let id = r.get("id").and_then(|v| v.as_str()).unwrap_or("?");
            for k in r.keys() {
                if !ROUTE_ATTRS.contains(&k.as_str()) {
                    fail(&mut out, id, format!("unknown attribute \"{}\"", k));
                }
            }
        }
    }
    let mut seen = std::collections::BTreeSet::new();
    let governed: Vec<String> = bundles(repo).into_iter().filter(|((l, _), _)| l == "route").flat_map(|(_, (_, r))| r).collect();
    for r in &routes.route {
        if !seen.insert(r.id.clone()) {
            fail(&mut out, &r.id, "id used twice".into());
        }
        if !TIERS.contains(&r.tier.as_str()) {
            fail(&mut out, &r.id, format!("tier \"{}\" is not one of {}", r.tier, TIERS.join(", ")));
        }
        for a in &r.auth {
            if !AUTH_KINDS.contains(&a.as_str()) {
                fail(&mut out, &r.id, format!("auth \"{}\" is not one of {}", a, AUTH_KINDS.join(", ")));
            }
        }
        if (r.tier == "public") != r.auth.is_empty() {
            fail(&mut out, &r.id, "public routes, and only they, take no credential".into());
        }
        if !r.prefix.starts_with('/') {
            fail(&mut out, &r.id, "prefix is not a path".into());
        }
        match r.tenant_from.as_deref() {
            None if !r.auth.is_empty() => fail(&mut out, &r.id, "a route that takes a credential names tenant_from".into()),
            Some("path") if !r.prefix.contains("{tenant}") => fail(&mut out, &r.id, "tenant_from = \"path\" without {tenant} in the prefix".into()),
            Some("path") | Some("principal") | None => {}
            Some(x) => fail(&mut out, &r.id, format!("tenant_from \"{}\" is not path or principal", x)),
        }
        if r.tenant_param.is_some() && r.tenant_from.as_deref() != Some("principal") {
            fail(&mut out, &r.id, "tenant_param needs tenant_from = \"principal\"".into());
        }
        if r.scope.is_some() && r.reads() {
            fail(&mut out, &r.id, "scope on a read route (reads are governed by policy)".into());
        }
        match r.encoded_slash.as_deref() {
            None | Some("refuse") | Some("pass") => {}
            Some(x) => fail(&mut out, &r.id, format!("encoded_slash \"{}\" is not refuse or pass", x)),
        }
        for m in &r.methods {
            if !["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"].contains(&m.to_ascii_uppercase().as_str()) {
                fail(&mut out, &r.id, format!("method \"{}\"", m));
            }
        }
        if !upstreams.upstream.iter().any(|u| u.name == r.upstream) {
            fail(&mut out, &r.id, format!("upstream \"{}\" is not in gateway/upstreams.toml", r.upstream));
        }
        if !r.auth.is_empty() && !governed.contains(&r.id) {
            fail(&mut out, &r.id, "no route bundle governs it".into());
        }
    }
    for ((layer, name), (_, rs)) in bundles(repo) {
        for id in rs.iter().filter(|id| !routes.route.iter().any(|r| &&r.id == id)) {
            out.push(Finding::new("C7-routes", format!("policies/{}/{}", layer, name), format!("governs route \"{}\", which does not exist", id)));
        }
    }
    Ok((routes, out))
}

fn row(r: &Route, limits: &LimitsFile, bundles: &BTreeMap<(String, String), (i64, Vec<String>)>) -> String {
    let methods = if r.methods.is_empty() { "*".to_string() } else { r.methods.join(",") };
    let auth = if r.auth.is_empty() { "none".to_string() } else { r.auth.join(",") };
    let tenant = match (r.tenant_from.as_deref(), r.tenant_param.as_deref()) {
        (Some("principal"), Some(p)) => format!("principal (query {})", p),
        (Some(x), _) => x.to_string(),
        (None, _) => "-".into(),
    };
    let path = format!("canonical, %2F {}", r.encoded_slash.as_deref().unwrap_or("refuse"));
    let lims: Vec<String> = limits.limiter.iter().filter(|l| l.tiers.contains(&r.tier)).map(|l| format!("{}({} by {})", l.name, l.kind, l.key)).collect();
    let mut policy = Vec::new();
    if !r.auth.is_empty() {
        for layer in LAYERS {
            for ((l, name), (v, rs)) in bundles {
                if l == layer && (*layer != "route" || rs.contains(&r.id)) {
                    policy.push(format!("{}/{}.v{}", l, name, v));
                }
            }
        }
    }
    format!(
        "{:18} {:26} {:22} {:8} {:11} {:24} {:20} limiters: {}  policy: {}",
        r.id,
        r.prefix,
        methods,
        r.tier,
        auth,
        tenant,
        path,
        if lims.is_empty() { "-".into() } else { lims.join(", ") },
        if policy.is_empty() { "-".into() } else { policy.join(", ") }
    )
}

pub fn run(repo: &Path) -> Result<bool, String> {
    let (routes, findings) = findings(repo)?;
    let limits: LimitsFile = model::read(repo, "gateway/limits.toml")?;
    let b = bundles(repo);
    println!("{:18} {:26} {:22} {:8} {:11} {:24} {:20} ...", "route", "prefix", "methods", "tier", "auth", "tenant", "path");
    for r in &routes.route {
        println!("{}", row(r, &limits, &b));
    }
    if routes.basic_fallback {
        println!("basic_fallback: every route that takes a credential also takes HTTP Basic");
    }
    for f in &findings {
        println!("{}", f);
    }
    eprintln!("audit-routes: {} route(s), {} finding(s)", routes.route.len(), findings.len());
    Ok(findings.is_empty())
}
