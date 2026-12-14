//! H2 (ADR 0006): the error taxonomy, rendering, and no panics.
//!
//! H2-taxonomy: every `AppError::new` names a code literally, every code has an entry in
//! errors/taxonomy.toml, and every entry is constructed somewhere.
//! H2-render: error responses are built only in gk-core/src/error.rs and rendered only by the
//! trace slot.
//! H2-unwrap: no `unwrap`, `expect`, `panic!`, `unreachable!`, `todo!` or `unimplemented!` outside
//! tests.
use super::h1_stack::is_call;
use super::{Ctx, Finding, Kind};
use std::collections::{BTreeMap, BTreeSet};

const ERROR_RS: &str = "crates/gk-core/src/error.rs";
const TRACE_RS: &str = "crates/gk-gateway/src/layers/trace.rs";
const OK_STATUS: &[&str] = &[
    "CONTINUE", "SWITCHING_PROTOCOLS", "PROCESSING", "OK", "CREATED", "ACCEPTED", "NON_AUTHORITATIVE_INFORMATION", "NO_CONTENT",
    "RESET_CONTENT", "PARTIAL_CONTENT", "MULTI_STATUS", "ALREADY_REPORTED", "IM_USED", "MULTIPLE_CHOICES", "MOVED_PERMANENTLY", "FOUND",
    "SEE_OTHER", "NOT_MODIFIED", "USE_PROXY", "TEMPORARY_REDIRECT", "PERMANENT_REDIRECT",
];
const PANICS: &[&str] = &["panic", "unreachable", "todo", "unimplemented"];

pub fn check(ctx: &Ctx<'_>) -> Vec<Finding> {
    let mut out = Vec::new();
    let taxonomy = match crate::model::taxonomy(ctx.repo) {
        Ok(t) => t,
        Err(e) => return vec![Finding::new("H2-taxonomy", "errors/taxonomy.toml", e)],
    };
    for (code, entry) in &taxonomy {
        let status = entry.get("status").and_then(|v| v.as_integer()).unwrap_or(0);
        if !(400..=599).contains(&status) {
            out.push(Finding::new("H2-taxonomy", format!("errors/taxonomy.toml#{}", code), "status is not an error status"));
        }
        if entry.get("message").and_then(|v| v.as_str()).map(str::is_empty).unwrap_or(true) {
            out.push(Finding::new("H2-taxonomy", format!("errors/taxonomy.toml#{}", code), "no public message"));
        }
        for key in entry.keys() {
            if !["status", "message", "retry_after", "expose_detail", "www_authenticate"].contains(&key.as_str()) {
                out.push(Finding::new("H2-taxonomy", format!("errors/taxonomy.toml#{}", code), format!("unknown field \"{}\"", key)));
            }
        }
    }
    let mut constructed: BTreeMap<String, (String, usize)> = BTreeMap::new();
    for f in &ctx.ws.files {
        for (i, t) in f.code() {
            // AppError::new(<code>, ...)
            if t.ident("new") && i >= 2 && f.tok(i - 1).map(|p| p.punct("::")).unwrap_or(false) && f.tok(i - 2).map(|p| p.ident("AppError")).unwrap_or(false) && is_call(f, i) {
                match f.string_at(i + 2) {
                    Some(code) => {
                        constructed.entry(code.clone()).or_insert((f.rel.clone(), t.line));
                        if !taxonomy.contains_key(&code) {
                            out.push(Finding::at("H2-taxonomy", &f.rel, t.line, format!("AppError code \"{}\" has no entry in errors/taxonomy.toml", code)));
                        }
                    }
                    None => out.push(Finding::at("H2-taxonomy", &f.rel, t.line, "AppError code is not a string literal")),
                }
            }
            // StatusCode::<error status>
            if t.ident("StatusCode") && f.rel != ERROR_RS && f.tok(i + 1).map(|p| p.punct("::")).unwrap_or(false) {
                if let Some(c) = f.tok(i + 2) {
                    if c.kind == Kind::Ident && !OK_STATUS.contains(&c.text.as_str()) {
                        out.push(Finding::at("H2-render", &f.rel, t.line, "error response built outside gk-core/src/error.rs"));
                    }
                }
            }
            // render(...) as a function call
            if t.ident("render") && f.tok(i + 1).map(|n| n.kind == Kind::Open('(')).unwrap_or(false) {
                let prev = i.checked_sub(1).and_then(|j| f.tok(j));
                let is_definition = prev.map(|p| p.ident("fn")).unwrap_or(false);
                let is_method = prev.map(|p| p.punct(".")).unwrap_or(false);
                if !is_definition && !is_method && f.rel != ERROR_RS && f.rel != TRACE_RS {
                    out.push(Finding::at("H2-render", &f.rel, t.line, "error response rendered outside the trace slot"));
                }
            }
            // unwrap / expect / panics
            if (t.ident("unwrap") || t.ident("expect")) && i >= 1 && f.tok(i - 1).map(|p| p.punct(".") || p.punct("::")).unwrap_or(false) {
                out.push(Finding::at("H2-unwrap", &f.rel, t.line, format!("{} outside tests", t.text)));
            }
            if t.kind == Kind::Ident && PANICS.contains(&t.text.as_str()) && f.tok(i + 1).map(|p| p.punct("!")).unwrap_or(false) {
                out.push(Finding::at("H2-unwrap", &f.rel, t.line, format!("{}! outside tests", t.text)));
            }
        }
    }
    let used: BTreeSet<&String> = constructed.keys().collect();
    for code in taxonomy.keys() {
        if !used.contains(code) {
            out.push(Finding::new("H2-taxonomy", format!("errors/taxonomy.toml#{}", code), "code is never constructed"));
        }
    }
    out
}
