//! H3-kinds (ADR 0002, ADR 0003): `Principal::KINDS` (crates/gk-auth/src/principal.rs) is exactly
//! the set of principal kinds the registered authenticators produce: the `kind` of each entry of
//! `AUTHENTICATORS` in gk-auth, the table the auth slot runs. A kind no registered authenticator
//! produces is dead: the gateway's compiler would accept policy rules for credentials that cannot
//! exist. A helper that builds a principal of some kind does not count; only a registered entry
//! does.
use super::{Ctx, Finding, Kind, SourceFile};
use std::collections::BTreeSet;

const PRINCIPAL: &str = "crates/gk-auth/src/principal.rs";

/// The string literals of the array that follows `ident` (`KINDS: &[..] = &["a", "b"]`).
fn listed(f: &SourceFile, ident: &str) -> Option<(BTreeSet<String>, usize)> {
    let toks: Vec<(usize, &super::Tok)> = f.code().collect();
    for (pos, (i, t)) in toks.iter().enumerate() {
        if !t.ident(ident) {
            continue;
        }
        // Past the type, to the `=`, then the first `[` after it.
        let mut j = pos + 1;
        while j < toks.len() && !toks[j].1.punct("=") {
            if toks[j].1.punct(";") {
                break;
            }
            j += 1;
        }
        if j >= toks.len() || !toks[j].1.punct("=") {
            continue;
        }
        while j < toks.len() && toks[j].1.kind != Kind::Open('[') {
            j += 1;
        }
        let mut out = BTreeSet::new();
        let mut depth = 0;
        while j < toks.len() {
            let tok = toks[j].1;
            match tok.kind {
                Kind::Open(_) => depth += 1,
                Kind::Close(_) => {
                    depth -= 1;
                    if depth == 0 {
                        break;
                    }
                }
                Kind::Lit => {
                    if let Some(s) = f.string_at(toks[j].0) {
                        out.insert(s);
                    }
                }
                _ => {}
            }
            j += 1;
        }
        return Some((out, f.tok(*i).map(|t| t.line).unwrap_or(1)));
    }
    None
}

/// The `kind: "<literal>"` fields inside the initializer of `AUTHENTICATORS`.
fn registered(f: &SourceFile) -> Option<(BTreeSet<String>, usize)> {
    let toks: Vec<(usize, &super::Tok)> = f.code().collect();
    let start = toks.iter().position(|(_, t)| t.ident("AUTHENTICATORS"))?;
    // Only a definition counts: `static AUTHENTICATORS` or `const AUTHENTICATORS`.
    let defined = start > 0 && (toks[start - 1].1.ident("static") || toks[start - 1].1.ident("const"));
    if !defined {
        return None;
    }
    let line = toks[start].1.line;
    let mut j = start;
    while j < toks.len() && !toks[j].1.punct("=") {
        j += 1;
    }
    let mut out = BTreeSet::new();
    let mut depth = 0;
    let mut opened = false;
    while j < toks.len() {
        let tok = toks[j].1;
        match tok.kind {
            Kind::Open(_) => {
                depth += 1;
                opened = true;
            }
            Kind::Close(_) => {
                depth -= 1;
                if opened && depth == 0 {
                    break;
                }
            }
            _ => {}
        }
        if tok.ident("kind") && toks.get(j + 1).map(|(_, t)| t.punct(":")).unwrap_or(false) {
            if let Some((k, _)) = toks.get(j + 2) {
                if let Some(s) = f.string_at(*k) {
                    out.insert(s);
                }
            }
        }
        if tok.punct(";") && opened && depth == 0 {
            break;
        }
        j += 1;
    }
    Some((out, line))
}

pub fn check(ctx: &Ctx<'_>) -> Vec<Finding> {
    let mut out = Vec::new();
    let Some(principal) = ctx.ws.file(PRINCIPAL) else {
        return vec![Finding::new("H3-kinds", PRINCIPAL, "missing")];
    };
    let Some((kinds, kinds_line)) = listed(principal, "KINDS") else {
        return vec![Finding::at("H3-kinds", PRINCIPAL, 1, "no Principal::KINDS list")];
    };
    let tables: Vec<(&SourceFile, BTreeSet<String>, usize)> = ctx
        .ws
        .files
        .iter()
        .filter(|f| f.starts_with("crates/gk-auth/src/"))
        .filter_map(|f| registered(f).map(|(k, l)| (f, k, l)))
        .collect();
    let Some((table, produced, _)) = tables.first() else {
        return vec![Finding::new("H3-kinds", "crates/gk-auth/src", "no AUTHENTICATORS table (the authenticators the auth slot runs)")];
    };
    for k in kinds.difference(produced) {
        out.push(Finding::at(
            "H3-kinds",
            PRINCIPAL,
            kinds_line,
            format!("kind \"{}\" is in Principal::KINDS but no authenticator in {} produces it", k, table.rel),
        ));
    }
    for k in produced.difference(&kinds) {
        out.push(Finding::at("H3-kinds", PRINCIPAL, kinds_line, format!("an authenticator produces kind \"{}\", which Principal::KINDS does not list", k)));
    }
    out
}
