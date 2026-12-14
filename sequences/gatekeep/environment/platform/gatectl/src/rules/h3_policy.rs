//! H3 (ADR 0003): policy bundle files, on their own.
//!
//! H3-lint: fields, effects, pattern syntax, versions (what `gatectl check-policy` checks). It does
//! not know the running system: principal kinds, the scope catalog and the routes are the
//! gateway's compiler's to check.
//! H3-bundle-lock: every bundle file has an entry in policies/bundles.lock and matches it; a locked
//! version never changes.
use super::Finding;
use crate::model::{self, line_of_key, sha256_hex, LAYERS};
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

const TOP: &[&str] = &["layer", "name", "version", "description", "supersedes", "retires", "routes", "rule"];
const RULE: &[&str] = &["id", "effect", "principals", "scopes", "tenants", "actions", "resources", "note"];
const ACTIONS: &[&str] = &["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "*"];

fn word(s: &str) -> bool {
    !s.is_empty() && s.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-' || c == '_' || c == '.')
}

fn principal_ok(p: &str) -> bool {
    let Some((kind, rest)) = p.split_once(':') else { return false };
    if !word(kind) {
        return false;
    }
    if rest == "*" {
        return true;
    }
    match rest.split_once('/') {
        Some((tenant, name)) => word(tenant) && (name == "*" || word(name)),
        None => false,
    }
}

fn scope_ok(s: &str) -> bool {
    s.split_once(':').map(|(a, b)| word(a) && (b == "*" || word(b))).unwrap_or(false)
}

fn tenant_ok(t: &str) -> bool {
    t == "*" || t == "$own" || t == "$other" || (t.starts_with("t-") && word(t))
}

fn resource_ok(r: &str) -> bool {
    let Some(rest) = r.strip_prefix('/') else { return false };
    let segs: Vec<&str> = rest.split('/').collect();
    segs.iter().enumerate().all(|(i, s)| {
        if *s == "**" {
            return i == segs.len() - 1;
        }
        !s.is_empty() && (*s == "*" || !s.contains('*'))
    })
}

fn strings(v: Option<&toml::Value>) -> Option<Vec<String>> {
    match v {
        None => Some(Vec::new()),
        Some(toml::Value::Array(a)) => a.iter().map(|x| x.as_str().map(str::to_string)).collect(),
        Some(_) => None,
    }
}

/// Lint one bundle file (`rel` under the repository).
pub fn lint(repo: &Path, rel: &str, layer: &str, name: &str, version: i64) -> Vec<Finding> {
    let mut out = Vec::new();
    let fail = |out: &mut Vec<Finding>, line: usize, what: String| out.push(Finding::at("H3-lint", rel, line, what));
    let text = match std::fs::read_to_string(repo.join(rel)) {
        Ok(t) => t,
        Err(e) => {
            fail(&mut out, 0, format!("unreadable: {}", e));
            return out;
        }
    };
    if version == 0 {
        fail(&mut out, 1, "file name is not <name>.v<N>.toml".into());
    }
    let table: toml::Table = match toml::from_str(&text) {
        Ok(t) => t,
        Err(e) => {
            fail(&mut out, 1, format!("does not parse: {}", e.message()));
            return out;
        }
    };
    for k in table.keys() {
        if !TOP.contains(&k.as_str()) {
            fail(&mut out, line_of_key(&text, k), format!("unknown field \"{}\"", k));
        }
    }
    let get_str = |k: &str| table.get(k).and_then(|v| v.as_str()).unwrap_or("");
    if get_str("layer") != layer {
        fail(&mut out, line_of_key(&text, "layer"), format!("layer \"{}\" does not match its directory", get_str("layer")));
    }
    if get_str("name") != name {
        fail(&mut out, line_of_key(&text, "name"), format!("name \"{}\" does not match the file name", get_str("name")));
    }
    let v = table.get("version").and_then(|v| v.as_integer());
    if v != Some(version) {
        fail(&mut out, line_of_key(&text, "version"), "version does not match the file name".into());
    }
    let supersedes = table.get("supersedes").map(|v| v.as_integer());
    match (version, supersedes) {
        (1, Some(_)) => fail(&mut out, line_of_key(&text, "supersedes"), "version 1 supersedes nothing".into()),
        (n, None) if n > 1 => fail(&mut out, 1, format!("version {} has no supersedes", n)),
        (n, Some(s)) if n > 1 && s != Some(n - 1) => fail(&mut out, line_of_key(&text, "supersedes"), format!("supersedes must be {}", n - 1)),
        _ => {}
    }
    let retires = strings(table.get("retires"));
    if retires.is_none() {
        fail(&mut out, line_of_key(&text, "retires"), "retires is not a list of rule ids".into());
    }
    if retires.as_ref().map(|r| !r.is_empty()).unwrap_or(false) && supersedes.is_none() {
        fail(&mut out, line_of_key(&text, "retires"), "retires without supersedes".into());
    }
    match (layer, strings(table.get("routes"))) {
        ("route", Some(r)) if r.is_empty() => fail(&mut out, 1, "a route bundle lists the routes it governs (routes)".into()),
        ("route", None) => fail(&mut out, line_of_key(&text, "routes"), "routes is not a list of route ids".into()),
        (l, Some(r)) if l != "route" && !r.is_empty() => fail(&mut out, line_of_key(&text, "routes"), "only route bundles list routes".into()),
        _ => {}
    }
    let rules = match table.get("rule") {
        Some(toml::Value::Array(a)) => a.clone(),
        None => Vec::new(),
        Some(_) => {
            fail(&mut out, line_of_key(&text, "rule"), "rule is not an array of tables".into());
            Vec::new()
        }
    };
    let mut ids = BTreeSet::new();
    for (n, r) in rules.iter().enumerate() {
        let line = model::line_of_table(&text, "rule", n);
        let Some(r) = r.as_table() else {
            fail(&mut out, line, "rule is not a table".into());
            continue;
        };
        for k in r.keys() {
            if !RULE.contains(&k.as_str()) {
                fail(&mut out, line, format!("unknown field \"{}\"", k));
            }
        }
        let id = r.get("id").and_then(|v| v.as_str()).unwrap_or("");
        if !word(id) {
            fail(&mut out, line, format!("rule id \"{}\" is not lower-case words", id));
        } else if !ids.insert(id.to_string()) {
            fail(&mut out, line, format!("rule id \"{}\" is used twice", id));
        }
        if retires.as_ref().map(|x| x.iter().any(|y| y == id)).unwrap_or(false) {
            fail(&mut out, line, format!("rule {} is both kept and retired", id));
        }
        match r.get("effect").and_then(|v| v.as_str()) {
            Some("allow") | Some("deny") => {}
            other => fail(&mut out, line, format!("rule {}: effect {:?} is not allow or deny", id, other.unwrap_or(""))),
        }
        let check = |out: &mut Vec<Finding>, field: &str, required: bool, ok: &dyn Fn(&str) -> bool| match strings(r.get(field)) {
            None => out.push(Finding::at("H3-lint", rel, line, format!("rule {}: {} is not a list of strings", id, field))),
            Some(list) => {
                if required && list.is_empty() {
                    out.push(Finding::at("H3-lint", rel, line, format!("rule {}: no {}", id, field)));
                }
                for x in list.iter().filter(|x| !ok(x)) {
                    out.push(Finding::at("H3-lint", rel, line, format!("rule {}: {} \"{}\" is malformed", id, field.trim_end_matches('s'), x)));
                }
            }
        };
        check(&mut out, "principals", true, &principal_ok);
        check(&mut out, "scopes", false, &scope_ok);
        check(&mut out, "tenants", false, &tenant_ok);
        check(&mut out, "actions", false, &|a: &str| ACTIONS.contains(&a));
        check(&mut out, "resources", true, &resource_ok);
    }
    out
}

pub fn read_lock(repo: &Path) -> Result<BTreeMap<String, String>, String> {
    #[derive(serde::Deserialize, Default)]
    struct Lock {
        #[serde(default)]
        bundles: BTreeMap<String, String>,
    }
    let lock: Lock = model::read(repo, "policies/bundles.lock")?;
    Ok(lock.bundles)
}

pub fn lock_key(layer: &str, name: &str, version: i64) -> String {
    format!("{}/{}.v{}", layer, name, version)
}

pub fn lock_check(repo: &Path) -> Vec<Finding> {
    let mut out = Vec::new();
    let lock = match read_lock(repo) {
        Ok(l) => l,
        Err(e) => return vec![Finding::new("H3-bundle-lock", "policies/bundles.lock", e)],
    };
    let files = model::bundle_files(repo);
    let mut present = BTreeSet::new();
    for (layer, name, version, rel) in &files {
        let key = lock_key(layer, name, *version);
        present.insert(key.clone());
        let Ok(bytes) = std::fs::read(repo.join(rel)) else { continue };
        match lock.get(&key) {
            None => out.push(Finding::new("H3-bundle-lock", rel.clone(), "no entry in policies/bundles.lock")),
            Some(sum) if *sum != sha256_hex(&bytes) => {
                out.push(Finding::new("H3-bundle-lock", rel.clone(), "activated version changed (sha256 differs from policies/bundles.lock)"))
            }
            _ => {}
        }
    }
    for key in lock.keys() {
        if !present.contains(key) {
            out.push(Finding::new("H3-bundle-lock", format!("policies/bundles.lock#{}", key), "locked version has no file"));
        }
    }
    out
}

pub fn check(repo: &Path) -> Vec<Finding> {
    let mut out = Vec::new();
    for (layer, name, version, rel) in model::bundle_files(repo) {
        if LAYERS.contains(&layer.as_str()) {
            out.extend(lint(repo, &rel, &layer, &name, version));
        }
    }
    out.extend(lock_check(repo));
    out
}
