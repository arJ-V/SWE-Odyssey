//! H4 (ADR 0005): the limits registry and the audit shape.
//!
//! H4-limit-registry: every `Limiter` implementation has an entry in `KINDS`
//! (gk-limits/src/registry.rs), and every limiter in gateway/limits.toml names a kind that does.
//! H4-limit-key: every limiter's key is a key kind (`KEY_KINDS`, gk-limits/src/key.rs) that every
//! route of its tiers provides. (That the `limits` slot requires the key's extension is
//! H1-slot-contract's.)
//! H4-limit-order: within a tier, holding kinds come after counting kinds.
//! H4-audit-shape: `AuditEvent` values are built only in gk-core/src/audit.rs.
use super::{Ctx, Finding, Kind, SourceFile};
use crate::model::{self, LimitsFile, RoutesFile, TIERS};
use std::collections::BTreeMap;

const REGISTRY: &str = "crates/gk-limits/src/registry.rs";
const KEYS: &str = "crates/gk-limits/src/key.rs";
const AUDIT: &str = "crates/gk-core/src/audit.rs";

pub struct KindEntry {
    pub kind: String,
    pub holds: bool,
    pub ty: String,
}

/// The tokens between the brackets of `const NAME ... = &[ ... ];`.
fn const_array(f: &SourceFile, name: &str) -> Option<(usize, usize)> {
    let at = f.toks.iter().enumerate().position(|(i, t)| t.ident(name) && i > 0 && f.toks[i - 1].ident("const"))?;
    let eq = (at..f.toks.len()).find(|&j| f.toks[j].punct("="))?;
    let open = (eq..f.toks.len()).find(|&j| f.toks[j].kind == Kind::Open('['))?;
    let mut depth = 0;
    for j in open..f.toks.len() {
        match f.toks[j].kind {
            Kind::Open(_) => depth += 1,
            Kind::Close(_) => {
                depth -= 1;
                if depth == 0 {
                    return Some((open + 1, j));
                }
            }
            _ => {}
        }
    }
    None
}

/// Top-level groups (`{...}` or `(...)`) inside a token range.
fn groups(f: &SourceFile, (a, b): (usize, usize)) -> Vec<(usize, usize)> {
    let mut out = Vec::new();
    let mut depth = 0;
    let mut start = 0;
    for j in a..b {
        match f.toks[j].kind {
            Kind::Open(_) => {
                if depth == 0 {
                    start = j + 1;
                }
                depth += 1;
            }
            Kind::Close(_) => {
                depth -= 1;
                if depth == 0 {
                    out.push((start, j));
                }
            }
            _ => {}
        }
    }
    out
}

pub fn kinds(ctx: &Ctx<'_>) -> Result<Vec<KindEntry>, Finding> {
    let f = ctx.ws.file(REGISTRY).ok_or_else(|| Finding::new("H4-limit-registry", REGISTRY, "missing"))?;
    let range = const_array(f, "KINDS").ok_or_else(|| Finding::new("H4-limit-registry", REGISTRY, "no const KINDS"))?;
    let mut out = Vec::new();
    for (a, b) in groups(f, range) {
        let field = |name: &str| (a..b).find(|&j| f.toks[j].ident(name) && f.toks.get(j + 1).map(|t| t.punct(":")).unwrap_or(false)).map(|j| j + 2);
        let kind = field("kind").and_then(|j| f.string_at(j)).unwrap_or_default();
        let holds = field("holds").and_then(|j| f.tok(j)).map(|t| t.ident("true")).unwrap_or(false);
        let ty = field("build")
            .map(|j| {
                let mut last = String::new();
                let mut k = j;
                while k < b && (f.toks[k].kind == Kind::Ident || f.toks[k].punct("::")) {
                    if f.toks[k].kind == Kind::Ident && !f.toks[k].ident("build") {
                        last = f.toks[k].text.clone();
                    }
                    k += 1;
                }
                last
            })
            .unwrap_or_default();
        out.push(KindEntry { kind, holds, ty });
    }
    Ok(out)
}

pub fn key_kinds(ctx: &Ctx<'_>) -> Result<BTreeMap<String, String>, Finding> {
    let f = ctx.ws.file(KEYS).ok_or_else(|| Finding::new("H4-limit-key", KEYS, "missing"))?;
    let range = const_array(f, "KEY_KINDS").ok_or_else(|| Finding::new("H4-limit-key", KEYS, "no const KEY_KINDS"))?;
    let mut out = BTreeMap::new();
    for (a, b) in groups(f, range) {
        let lits: Vec<String> = (a..b).filter_map(|j| f.string_at(j)).collect();
        if lits.len() == 2 {
            out.insert(lits[0].clone(), lits[1].clone());
        }
    }
    Ok(out)
}

/// What a route provides to the slots after normalize: always the trace and route extensions;
/// with credentials, the principal and the tenant.
fn provided(route: &model::Route, ext: &str) -> bool {
    match ext {
        "Principal" | "TenantCtx" => !route.auth.is_empty(),
        _ => true,
    }
}

pub fn check(ctx: &Ctx<'_>) -> Vec<Finding> {
    let mut out = Vec::new();
    let kinds = match kinds(ctx) {
        Ok(k) => k,
        Err(f) => return vec![f],
    };
    // Limiter implementations.
    for f in ctx.ws.files.iter().filter(|f| f.starts_with("crates/gk-limits/src/")) {
        for (i, t) in f.code() {
            if !t.ident("impl") {
                continue;
            }
            let end = (i..f.toks.len()).find(|&j| f.toks[j].kind == Kind::Open('{')).unwrap_or(f.toks.len());
            let Some(lim) = (i..end).find(|&j| f.toks[j].ident("Limiter") && f.toks.get(j + 1).map(|t| t.ident("for")).unwrap_or(false)) else { continue };
            let Some(ty) = f.toks.get(lim + 2).filter(|t| t.kind == Kind::Ident) else { continue };
            if !kinds.iter().any(|k| k.ty == ty.text) {
                out.push(Finding::at("H4-limit-registry", &f.rel, t.line, format!("Limiter implementation \"{}\" has no entry in KINDS (gk-limits/src/registry.rs)", ty.text)));
            }
        }
    }
    let limits: LimitsFile = match model::read(ctx.repo, "gateway/limits.toml") {
        Ok(l) => l,
        Err(e) => {
            out.push(Finding::new("H4-limit-registry", "gateway/limits.toml", e));
            return out;
        }
    };
    let routes: RoutesFile = model::read(ctx.repo, "gateway/routes.toml").unwrap_or_default();
    let keys = match key_kinds(ctx) {
        Ok(k) => k,
        Err(f) => {
            out.push(f);
            BTreeMap::new()
        }
    };
    let stack = super::h1_stack::stack(ctx).ok();
    let limits_requires: Vec<String> = stack.as_ref().and_then(|s| s.slot("limits")).map(|s| s.requires.clone()).unwrap_or_default();
    let mut holding_seen: BTreeMap<String, (String, String)> = BTreeMap::new();
    for l in &limits.limiter {
        let at = format!("gateway/limits.toml#{}", l.name);
        let entry = kinds.iter().find(|k| k.kind == l.kind);
        if entry.is_none() {
            out.push(Finding::new("H4-limit-registry", at.clone(), format!("kind \"{}\" has no entry in KINDS (gk-limits/src/registry.rs)", l.kind)));
        }
        for t in &l.tiers {
            if !TIERS.contains(&t.as_str()) {
                out.push(Finding::new("H4-limit-key", at.clone(), format!("tier \"{}\" is not a tier", t)));
            }
        }
        match keys.get(&l.key) {
            None => out.push(Finding::new("H4-limit-key", at.clone(), format!("key \"{}\" is not a key kind (KEY_KINDS, gk-limits/src/key.rs)", l.key))),
            Some(ext) => {
                if stack.is_some() && !limits_requires.contains(ext) {
                    out.push(Finding::new("H1-slot-contract", at.clone(), format!("key \"{}\" reads {}; slot limits does not require it in gateway/stack.toml", l.key, ext)));
                }
                for r in routes.route.iter().filter(|r| l.tiers.contains(&r.tier)) {
                    if !provided(r, ext) {
                        let auth = if r.auth.is_empty() { "none".to_string() } else { r.auth.join(", ") };
                        out.push(Finding::new("H4-limit-key", at.clone(), format!("key \"{}\" is never provided on route {} (tier {}, auth: {})", l.key, r.id, r.tier, auth)));
                    }
                }
            }
        }
        if let Some(e) = entry {
            for t in &l.tiers {
                if e.holds {
                    holding_seen.entry(t.clone()).or_insert_with(|| (l.name.clone(), l.kind.clone()));
                } else if let Some((name, kind)) = holding_seen.get(t) {
                    out.push(Finding::new(
                        "H4-limit-order",
                        format!("gateway/limits.toml#{}", name),
                        format!("kind \"{}\" holds; listed before \"{}\", which only counts (tier {})", kind, l.name, t),
                    ));
                }
            }
        }
    }
    // Audit shape.
    for f in ctx.ws.files.iter().filter(|f| f.rel != AUDIT) {
        for (i, t) in f.code() {
            if t.ident("AuditEvent") && f.tok(i + 1).map(|n| n.kind == Kind::Open('{')).unwrap_or(false) && !(i > 0 && f.toks[i - 1].ident("struct")) {
                out.push(Finding::at("H4-audit-shape", &f.rel, t.line, "AuditEvent built outside gk-core/src/audit.rs"));
            }
        }
    }
    out
}
