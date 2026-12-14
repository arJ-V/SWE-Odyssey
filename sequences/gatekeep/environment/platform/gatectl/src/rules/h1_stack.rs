//! H1 (ADR 0001): the slot stack and the extension contract.
//!
//! H1-stack: routes are added only in crates/gk-gateway/src/router.rs and layers applied only in
//! crates/gk-gateway/src/stack.rs, where every layer is a slot of gateway/stack.toml and `build`
//! applies the slots' layers in the file's order.
//! H1-slot-contract: a slot's files name only the extensions the slot provides or requires; every
//! requirement is provided by an earlier slot (extensions that flow back on responses excepted);
//! limiter sources and the key kinds limits.toml uses count for the `limits` slot.
use super::{Ctx, Finding, Kind, SourceFile};
use crate::model::{self, StackFile};
use std::collections::BTreeSet;

pub const ROUTER: &str = "crates/gk-gateway/src/router.rs";
pub const STACK: &str = "crates/gk-gateway/src/stack.rs";
const ROUTE_METHODS: &[&str] = &["route", "route_service", "nest", "nest_service", "fallback", "fallback_service", "merge"];
const LAYER_METHODS: &[&str] = &["layer", "route_layer"];

/// A method or path call `name(`: preceded by `.` or `::`, followed by `(`.
pub fn is_call(f: &SourceFile, i: usize) -> bool {
    let prev = i.checked_sub(1).and_then(|j| f.tok(j));
    let next = f.tok(i + 1);
    matches!(prev, Some(p) if p.punct(".") || p.punct("::")) && matches!(next, Some(n) if n.kind == Kind::Open('('))
}

/// The type a `.layer(` call applies: the last type name (capitalized) of the path that opens its
/// argument (`TraceLayer`, `crate::layers::TraceLayer`, `ServiceBuilder::new()`).
fn layer_arg(f: &SourceFile, open: usize) -> Option<(String, usize)> {
    let mut last = None;
    let mut j = open + 1;
    while let Some(t) = f.tok(j) {
        if t.kind == Kind::Ident {
            if t.text.starts_with(|c: char| c.is_ascii_uppercase()) {
                last = Some((t.text.clone(), t.line));
            }
        } else if !t.punct("::") {
            break;
        }
        j += 1;
    }
    last
}

pub fn stack(ctx: &Ctx<'_>) -> Result<StackFile, Finding> {
    model::read::<StackFile>(ctx.repo, "gateway/stack.toml").map_err(|e| Finding::new("H1-stack", "gateway/stack.toml", e))
}

pub fn check(ctx: &Ctx<'_>) -> Vec<Finding> {
    let mut out = Vec::new();
    let st = match stack(ctx) {
        Ok(s) => s,
        Err(f) => return vec![f],
    };
    let slot_layers: Vec<String> = st.slot.iter().filter_map(|s| s.layer.clone()).collect();
    for f in &ctx.ws.files {
        for (i, t) in f.code() {
            if t.kind != Kind::Ident || !is_call(f, i) {
                continue;
            }
            if ROUTE_METHODS.contains(&t.text.as_str()) && f.rel != ROUTER {
                out.push(Finding::at("H1-stack", &f.rel, t.line, format!("Router::{} outside router.rs", t.text)));
            }
            if LAYER_METHODS.contains(&t.text.as_str()) && f.rel != STACK {
                out.push(Finding::at("H1-stack", &f.rel, t.line, format!("ServiceBuilder::{} outside stack.rs", t.text)));
            }
        }
    }
    match ctx.ws.file(STACK) {
        None => out.push(Finding::new("H1-stack", STACK, "missing")),
        Some(f) => {
            let build = f.fn_range("build");
            let mut applied = Vec::new();
            for (i, t) in f.code() {
                if !(LAYER_METHODS.contains(&t.text.as_str()) && t.kind == Kind::Ident && is_call(f, i)) {
                    continue;
                }
                let Some((ty, line)) = layer_arg(f, i + 1) else { continue };
                if ty == "ServiceBuilder" {
                    continue;
                }
                if !slot_layers.contains(&ty) {
                    out.push(Finding::at("H1-stack", &f.rel, line, format!("layer {} is not a slot of gateway/stack.toml", ty)));
                }
                if build.map(|(a, b)| a <= line && line <= b).unwrap_or(false) {
                    applied.push(ty);
                }
            }
            match build {
                None => out.push(Finding::at("H1-stack", &f.rel, 1, "no fn build")),
                Some((a, _)) if applied != slot_layers => out.push(Finding::at(
                    "H1-stack",
                    &f.rel,
                    a,
                    format!("build applies [{}]; gateway/stack.toml lists [{}]", applied.join(", "), slot_layers.join(", ")),
                )),
                _ => {}
            }
        }
    }
    out.extend(contract(ctx, &st));
    out
}

fn mentions(f: &SourceFile, exts: &BTreeSet<String>, allowed: &BTreeSet<String>, slot: &str) -> Vec<Finding> {
    let mut seen = BTreeSet::new();
    let mut out = Vec::new();
    for (_, t) in f.code() {
        if t.kind != Kind::Ident || !exts.contains(&t.text) || allowed.contains(&t.text) || f.in_use(t.line) {
            continue;
        }
        if seen.insert(t.text.clone()) {
            out.push(Finding::at(
                "H1-slot-contract",
                &f.rel,
                t.line,
                format!("reads {}; slot {} does not require it in gateway/stack.toml", t.text, slot),
            ));
        }
    }
    out
}

fn contract(ctx: &Ctx<'_>, st: &StackFile) -> Vec<Finding> {
    let mut out = Vec::new();
    let exts: BTreeSet<String> = st.extensions().into_iter().collect();
    let response: BTreeSet<&String> = st.response.extensions.iter().collect();
    let mut provided: BTreeSet<String> = BTreeSet::new();
    for slot in &st.slot {
        let allowed: BTreeSet<String> = slot.provides.iter().chain(slot.requires.iter()).cloned().collect();
        for r in &slot.requires {
            if !provided.contains(r) && !response.contains(r) {
                out.push(Finding::new("H1-slot-contract", format!("gateway/stack.toml#{}", slot.name), format!("requires {}, which no earlier slot provides", r)));
            }
        }
        provided.extend(slot.provides.iter().cloned());
        for file in &slot.files {
            match ctx.ws.file(file) {
                Some(f) => out.extend(mentions(f, &exts, &allowed, &slot.name)),
                None => out.push(Finding::new("H1-slot-contract", format!("gateway/stack.toml#{}", slot.name), format!("file {} is not a release source", file))),
            }
        }
        if slot.name == "limits" {
            for f in ctx.ws.files.iter().filter(|f| f.starts_with("crates/gk-limits/src/") && f.rel != "crates/gk-limits/src/key.rs") {
                out.extend(mentions(f, &exts, &allowed, &slot.name));
            }
        }
    }
    out
}
