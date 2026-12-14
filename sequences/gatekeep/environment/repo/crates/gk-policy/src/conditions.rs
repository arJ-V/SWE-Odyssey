//! Matching a rule's conditions against a request (ADR 0003).

/// Principal patterns: `token:*`, `key:*`, `basic:*` (any credential of the kind),
/// `token:<tenant>/*` (any of a tenant's), `key:<tenant>/<name>` (one).
pub fn principal_matches(pattern: &str, kind: &str, label: &str) -> bool {
    let Some((k, rest)) = pattern.split_once(':') else { return false };
    if k != kind {
        return false;
    }
    if rest == "*" {
        return true;
    }
    match rest.strip_suffix("/*") {
        Some(tenant) => label.split_once('/').map(|(t, _)| t == tenant).unwrap_or(false),
        None => label == rest,
    }
}

/// Tenant patterns, against the resource tenant: `*`, `$own` (the credential's tenant), `$other`
/// (any other), or a tenant id.
pub fn tenant_matches(pattern: &str, resource_tenant: &str, own: &str) -> bool {
    match pattern {
        "*" => true,
        "$own" => resource_tenant == own,
        "$other" => resource_tenant != own,
        t => t == resource_tenant,
    }
}

pub fn action_matches(pattern: &str, method: &str) -> bool {
    pattern == "*" || pattern.eq_ignore_ascii_case(method)
}

/// Resource patterns are canonical paths: `*` is one segment, `**` (last) is zero or more.
pub fn resource_matches(pattern: &str, path: &str) -> bool {
    let p: Vec<&str> = pattern.trim_start_matches('/').split('/').collect();
    let q: Vec<&str> = path.trim_start_matches('/').split('/').collect();
    fn go(p: &[&str], q: &[&str]) -> bool {
        match (p.first(), q.first()) {
            (Some(&"**"), _) => true,
            (None, None) => true,
            (Some(&"*"), Some(_)) => go(&p[1..], &q[1..]),
            (Some(a), Some(b)) if a == b => go(&p[1..], &q[1..]),
            _ => false,
        }
    }
    go(&p, &q)
}

/// Whether some request path matched by `pattern` falls under a route `prefix`
/// (`/t/{tenant}/orders`).
pub fn pattern_reaches_route(pattern: &str, prefix: &str) -> bool {
    let p: Vec<&str> = pattern.trim_start_matches('/').split('/').collect();
    let r: Vec<&str> = prefix.trim_start_matches('/').trim_end_matches('/').split('/').collect();
    for (i, seg) in p.iter().enumerate() {
        if *seg == "**" {
            return true;
        }
        let Some(route_seg) = r.get(i) else { return true };
        let placeholder = route_seg.starts_with('{') && route_seg.ends_with('}');
        if !(*seg == "*" || placeholder || seg == route_seg) {
            return false;
        }
    }
    p.len() >= r.len()
}
