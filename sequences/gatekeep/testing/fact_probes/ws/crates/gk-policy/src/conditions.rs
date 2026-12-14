//! Pattern matching for principals and resources.

/// `token:*`, `key:<tenant>/<name>`, `token:<tenant>/*`.
pub fn principal_matches(pattern: &str, kind: &str, label: &str) -> bool {
    match pattern.split_once(':') {
        Some((k, "*")) => k == kind,
        Some((k, rest)) if k == kind => {
            if let Some(prefix) = rest.strip_suffix("/*") {
                label.strip_prefix(&format!("{}:", kind)).map(|l| l.starts_with(&format!("{}/", prefix))).unwrap_or(false)
            } else {
                label == pattern
            }
        }
        _ => false,
    }
}

/// Canonical path patterns: `*` one segment, `**` the rest.
pub fn resource_matches(pattern: &str, path: &str) -> bool {
    let p: Vec<&str> = pattern.trim_start_matches('/').split('/').collect();
    let q: Vec<&str> = path.trim_start_matches('/').split('/').collect();
    fn go(p: &[&str], q: &[&str]) -> bool {
        match (p.first(), q.first()) {
            (None, None) => true,
            (Some(&"**"), _) => true,
            (Some(&"*"), Some(_)) => go(&p[1..], &q[1..]),
            (Some(a), Some(b)) if a == b => go(&p[1..], &q[1..]),
            _ => false,
        }
    }
    go(&p, &q)
}

pub fn tenant_matches(pattern: &str, resource_tenant: &str, own: &str) -> bool {
    match pattern {
        "*" => true,
        "$own" => resource_tenant == own,
        t => t == resource_tenant,
    }
}
