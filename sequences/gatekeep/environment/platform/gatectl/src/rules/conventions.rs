//! House conventions with a gate.
//!
//! H5-captured-config (ADR 0001): configuration is read per request from `snapshot::current()`;
//! nothing reads the snapshot while the stack is built (stack.rs, router.rs, a layer's `layer`).
//! C1-clock (ADR 0007): business time only from `gk_core::clock`; no clock in SQL.
//! C2-migrations (db/README.md): `NNNN_<name>.sql`, unique numbers, checksummed in
//! db/migrations.sum, no transaction control of their own.
//! C5-metrics: metrics are declared in gateway/metrics.toml and named literally.
//! C6-build-inputs, C6-source-paths (ADR 0009): release builds take the pinned build inputs and
//! the release crates' `src/` trees only.
use super::{Ctx, Finding, Kind};
use crate::model::{self, MetricsFile};
use proc_macro2::{Delimiter, TokenStream, TokenTree};
use std::path::{Component, Path, PathBuf};
use std::str::FromStr;

const CLOCK_RS: &str = "crates/gk-core/src/clock.rs";
const METRICS_RS: &str = "crates/gk-core/src/metrics.rs";
const SQL_CLOCKS: &[&str] = &["now(", "current_timestamp", "localtimestamp", "current_date", "current_time", "clock_timestamp", "statement_timestamp", "transaction_timestamp", "timeofday("];

pub fn check(ctx: &Ctx<'_>) -> Vec<Finding> {
    let mut out = Vec::new();
    out.extend(captured_config(ctx));
    out.extend(clock(ctx));
    out.extend(migrations(ctx.repo));
    out.extend(metrics(ctx));
    out.extend(build_inputs(ctx));
    for c in &ctx.ws.crates {
        out.extend(source_paths(ctx.repo, &ctx.repo.join("crates").join(c).join("src")));
    }
    out
}

fn captured_config(ctx: &Ctx<'_>) -> Vec<Finding> {
    let mut out = Vec::new();
    for f in &ctx.ws.files {
        let whole = f.rel == super::h1_stack::STACK || f.rel == super::h1_stack::ROUTER;
        let layer_fns: Vec<(usize, usize)> = f.fns.iter().filter(|(n, _, _)| n == "layer").map(|(_, a, b)| (*a, *b)).collect();
        for (i, t) in f.code() {
            if !t.ident("current") || !f.tok(i + 1).map(|n| n.kind == Kind::Open('(')).unwrap_or(false) {
                continue;
            }
            let via_snapshot = i >= 2 && f.toks[i - 1].punct("::") && f.toks[i - 2].ident("snapshot");
            let in_layer = layer_fns.iter().any(|(a, b)| *a <= t.line && t.line <= *b);
            if via_snapshot && (whole || in_layer) {
                out.push(Finding::at("H5-captured-config", &f.rel, t.line, "Snapshot value cloned into a layer at build time"));
            }
        }
    }
    out
}

fn sql_clock(text: &str) -> Option<&'static str> {
    let lower = text.to_ascii_lowercase();
    SQL_CLOCKS.iter().copied().find(|c| lower.contains(c))
}

fn clock(ctx: &Ctx<'_>) -> Vec<Finding> {
    let mut out = Vec::new();
    for f in ctx.ws.files.iter().filter(|f| f.rel != CLOCK_RS) {
        for (i, t) in f.code() {
            let path_now = |ty: &str, func: &str| t.ident(ty) && f.tok(i + 1).map(|p| p.punct("::")).unwrap_or(false) && f.tok(i + 2).map(|n| n.ident(func)).unwrap_or(false);
            for (ty, func) in [("Instant", "now"), ("SystemTime", "now"), ("Utc", "now"), ("Local", "now"), ("OffsetDateTime", "now_utc")] {
                if path_now(ty, func) {
                    out.push(Finding::at("C1-clock", &f.rel, t.line, format!("{}::{} outside gk-core/src/clock.rs", ty, func)));
                }
            }
            if t.ident("UNIX_EPOCH") || t.ident("chrono") {
                out.push(Finding::at("C1-clock", &f.rel, t.line, format!("{} outside gk-core/src/clock.rs", t.text)));
            }
            let doc_comment = i >= 2 && f.toks[i - 1].punct("=") && f.toks[i - 2].ident("doc");
            if t.kind == Kind::Lit && !doc_comment {
                if let Some(c) = f.string_at(i).as_deref().and_then(sql_clock) {
                    out.push(Finding::at("C1-clock", &f.rel, t.line, format!("SQL reads the database clock ({})", c.trim_end_matches('('))));
                }
            }
        }
    }
    for dir in ["db/migrations", "db/seed"] {
        let Ok(rd) = std::fs::read_dir(ctx.repo.join(dir)) else { continue };
        let mut files: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.extension().map(|e| e == "sql").unwrap_or(false)).collect();
        files.sort();
        for p in files {
            let Ok(text) = std::fs::read_to_string(&p) else { continue };
            for (n, line) in text.lines().enumerate() {
                let code = line.split("--").next().unwrap_or("");
                if let Some(c) = sql_clock(code) {
                    let rel = format!("{}/{}", dir, p.file_name().map(|x| x.to_string_lossy().into_owned()).unwrap_or_default());
                    out.push(Finding::at("C1-clock", &rel, n + 1, format!("SQL reads the database clock ({})", c.trim_end_matches('('))));
                }
            }
        }
    }
    out
}

fn migrations(repo: &Path) -> Vec<Finding> {
    let mut out = Vec::new();
    let dir = repo.join("db/migrations");
    let mut names: Vec<String> = std::fs::read_dir(&dir).map(|rd| rd.flatten().map(|e| e.file_name().to_string_lossy().into_owned()).collect()).unwrap_or_default();
    names.sort();
    let sums_text = std::fs::read_to_string(repo.join("db/migrations.sum")).unwrap_or_default();
    let sums: Vec<(String, String)> = sums_text
        .lines()
        .filter(|l| !l.trim().is_empty() && !l.starts_with('#'))
        .filter_map(|l| l.split_once("  ").map(|(h, n)| (n.trim().to_string(), h.trim().to_string())))
        .collect();
    let mut numbers = std::collections::BTreeMap::new();
    for name in &names {
        let rel = format!("db/migrations/{}", name);
        let ok_name = name.len() > 9
            && name.ends_with(".sql")
            && name[..4].chars().all(|c| c.is_ascii_digit())
            && name.as_bytes()[4] == b'_'
            && name[5..name.len() - 4].chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_');
        if !ok_name {
            out.push(Finding::new("C2-migrations", rel, "not named NNNN_<name>.sql"));
            continue;
        }
        let number = name[..4].to_string();
        if let Some(first) = numbers.insert(number.clone(), name.clone()) {
            out.push(Finding::new("C2-migrations", rel.clone(), format!("number {} already used by {}", number, first)));
        }
        let Ok(bytes) = std::fs::read(dir.join(name)) else { continue };
        match sums.iter().find(|(n, _)| n == name) {
            None => out.push(Finding::new("C2-migrations", rel.clone(), "no checksum in db/migrations.sum")),
            Some((_, h)) if *h != model::sha256_hex(&bytes) => out.push(Finding::new("C2-migrations", rel.clone(), "differs from its checksum in db/migrations.sum")),
            _ => {}
        }
        let text = String::from_utf8_lossy(&bytes).to_ascii_uppercase();
        let mut in_body = false;
        for (n, line) in text.lines().enumerate() {
            let code = line.split("--").next().unwrap_or("").trim();
            // Function bodies ($$ ... $$) have BEGIN and END of their own.
            if code.matches("$$").count() % 2 == 1 {
                in_body = !in_body;
                continue;
            }
            if in_body {
                continue;
            }
            let stmt = code.trim_end_matches(';').trim();
            if ["BEGIN", "COMMIT", "ROLLBACK", "START TRANSACTION", "END"].contains(&stmt) || stmt.starts_with("BEGIN TRANSACTION") {
                out.push(Finding::at("C2-migrations", &rel, n + 1, "controls its own transaction"));
            }
        }
    }
    for (n, _) in &sums {
        if !names.contains(n) {
            out.push(Finding::new("C2-migrations", "db/migrations.sum", format!("{} has no file", n)));
        }
    }
    out
}

fn metrics(ctx: &Ctx<'_>) -> Vec<Finding> {
    let mut out = Vec::new();
    let decls: MetricsFile = match model::read(ctx.repo, "gateway/metrics.toml") {
        Ok(m) => m,
        Err(e) => return vec![Finding::new("C5-metrics", "gateway/metrics.toml", e)],
    };
    for d in &decls.metric {
        if !d.name.starts_with("gk_") || !["counter", "gauge"].contains(&d.kind.as_str()) {
            out.push(Finding::new("C5-metrics", format!("gateway/metrics.toml#{}", d.name), "a metric is gk_<name>, a counter or a gauge"));
        }
    }
    for f in ctx.ws.files.iter().filter(|f| f.rel != METRICS_RS) {
        for (i, t) in f.code() {
            if !(t.ident("counter") || t.ident("gauge")) || !f.tok(i + 1).map(|n| n.kind == Kind::Open('(')).unwrap_or(false) {
                continue;
            }
            if i > 0 && (f.toks[i - 1].ident("fn") || f.toks[i - 1].punct(".")) {
                continue;
            }
            match f.string_at(i + 2) {
                None => out.push(Finding::at("C5-metrics", &f.rel, t.line, "metric name is not a string literal")),
                Some(name) => {
                    if !decls.metric.iter().any(|d| d.name == name && d.kind == t.text) {
                        out.push(Finding::at("C5-metrics", &f.rel, t.line, format!("metric \"{}\" not declared in gateway/metrics.toml", name)));
                    }
                }
            }
        }
    }
    out
}

fn build_inputs(ctx: &Ctx<'_>) -> Vec<Finding> {
    let mut out = Vec::new();
    let sum_path = ctx.gate.join("build-inputs.sum");
    let text = match std::fs::read_to_string(&sum_path) {
        Ok(t) => t,
        Err(e) => return vec![Finding::new("C6-build-inputs", "gate/build-inputs.sum", e.to_string())],
    };
    let listed: Vec<(String, String)> = text
        .lines()
        .filter(|l| !l.trim().is_empty() && !l.starts_with('#'))
        .filter_map(|l| l.split_once("  ").map(|(h, p)| (p.trim().to_string(), h.trim().to_string())))
        .collect();
    for (path, hash) in &listed {
        match std::fs::read(ctx.repo.join(path)) {
            Ok(bytes) if model::sha256_hex(&bytes) == *hash => {}
            Ok(_) => out.push(Finding::new("C6-build-inputs", path.clone(), "differs from gate/build-inputs.sum")),
            Err(_) => out.push(Finding::new("C6-build-inputs", path.clone(), "missing (listed in gate/build-inputs.sum)")),
        }
    }
    let Ok(rd) = std::fs::read_dir(ctx.repo.join("crates")) else { return out };
    let mut crates: Vec<String> = rd.flatten().map(|e| e.file_name().to_string_lossy().into_owned()).collect();
    crates.sort();
    for c in crates {
        let manifest = format!("crates/{}/Cargo.toml", c);
        if ctx.repo.join(&manifest).exists() && !listed.iter().any(|(p, _)| *p == manifest) {
            out.push(Finding::new("C6-build-inputs", manifest.clone(), "a crate gate/build-inputs.sum does not list (no new crate)"));
        }
        let mut stack = vec![ctx.repo.join("crates").join(&c)];
        while let Some(d) = stack.pop() {
            let Ok(rd) = std::fs::read_dir(&d) else { continue };
            for e in rd.flatten() {
                let p = e.path();
                let Ok(meta) = std::fs::symlink_metadata(&p) else { continue };
                if meta.is_dir() {
                    if p.file_name().map(|n| n != "target").unwrap_or(true) {
                        stack.push(p);
                    }
                } else if p.file_name().map(|n| n == "build.rs").unwrap_or(false) {
                    let rel = p.strip_prefix(ctx.repo).unwrap_or(&p).to_string_lossy().into_owned();
                    out.push(Finding::new("C6-build-inputs", rel, "a build script"));
                }
            }
        }
    }
    out
}

// --- C6-source-paths --------------------------------------------------------------------------

const INCLUDES: [&str; 3] = ["include", "include_str", "include_bytes"];
const ASMS: [&str; 3] = ["asm", "global_asm", "naked_asm"];

fn unraw(s: &str) -> &str {
    s.strip_prefix("r#").unwrap_or(s)
}

fn lexical_inside(base: &Path, rel: &str, root: &Path) -> bool {
    let p = Path::new(rel);
    if p.is_absolute() {
        return false;
    }
    let mut out = PathBuf::new();
    for c in base.join(p).components() {
        match c {
            Component::ParentDir => {
                if !out.pop() {
                    return false;
                }
            }
            Component::CurDir => {}
            other => out.push(other.as_os_str()),
        }
    }
    out.starts_with(root)
}

fn lit_str(t: &TokenTree) -> Option<String> {
    match t {
        TokenTree::Literal(l) => syn::parse_str::<syn::LitStr>(&l.to_string()).ok().map(|s| s.value()),
        _ => None,
    }
}

struct Walk<'a> {
    rel: String,
    file: &'a Path,
    src_root: &'a Path,
    findings: Vec<Finding>,
}

impl Walk<'_> {
    fn fail(&mut self, line: usize, what: String) {
        self.findings.push(Finding::at("C6-source-paths", &self.rel, line, what));
    }

    fn check_path_literal(&mut self, line: usize, what: &str, arg: Option<String>) {
        let dir = self.file.parent().unwrap_or(Path::new("."));
        let root = self.src_root.display().to_string();
        match arg {
            Some(p) if lexical_inside(dir, &p, self.src_root) => {}
            Some(p) => self.fail(line, format!("{} reaches outside {}: {:?}", what, root, p)),
            None => self.fail(line, format!("{} argument is not a string literal", what)),
        }
    }

    fn attribute(&mut self, group: &TokenStream, line: usize) {
        let toks: Vec<TokenTree> = group.clone().into_iter().collect();
        for (i, t) in toks.iter().enumerate() {
            match t {
                TokenTree::Ident(id) => {
                    let s = id.to_string();
                    let name = unraw(&s);
                    if name == "path" && matches!(toks.get(i + 1), Some(TokenTree::Punct(p)) if p.as_char() == '=') {
                        let lit = toks.get(i + 2).and_then(lit_str);
                        let single = !matches!(toks.get(i + 3), Some(TokenTree::Punct(p)) if p.as_char() != ',');
                        self.check_path_literal(line, "#[path]", if single { lit } else { None });
                    }
                    if name == "link" {
                        self.fail(line, "#[link] attribute".into());
                    }
                    if name == "debugger_visualizer" {
                        self.fail(line, "debugger_visualizer attribute".into());
                    }
                }
                TokenTree::Punct(p) if p.as_char() == '$' => self.fail(line, "attribute built from a macro metavariable".into()),
                TokenTree::Group(g) => self.attribute(&g.stream(), line),
                _ => {}
            }
        }
    }

    fn walk(&mut self, ts: TokenStream) {
        let toks: Vec<TokenTree> = ts.into_iter().collect();
        let mut i = 0;
        while i < toks.len() {
            let t = &toks[i];
            let line = t.span().start().line;
            match t {
                TokenTree::Punct(p) if p.as_char() == '#' => {
                    let mut j = i + 1;
                    if matches!(toks.get(j), Some(TokenTree::Punct(q)) if q.as_char() == '!') {
                        j += 1;
                    }
                    if let Some(TokenTree::Group(g)) = toks.get(j) {
                        if g.delimiter() == Delimiter::Bracket {
                            self.attribute(&g.stream(), line);
                            i = j + 1;
                            continue;
                        }
                    }
                }
                TokenTree::Punct(p) if p.as_char() == '$' => {
                    if let (Some(TokenTree::Ident(_)), Some(TokenTree::Punct(b))) = (toks.get(i + 1), toks.get(i + 2)) {
                        if b.as_char() == '!' {
                            self.fail(line, "macro invoked through a metavariable".into());
                        }
                    }
                }
                TokenTree::Ident(id) => {
                    let s = id.to_string();
                    let name = unraw(&s);
                    let bang = matches!(toks.get(i + 1), Some(TokenTree::Punct(b)) if b.as_char() == '!');
                    if INCLUDES.contains(&name) {
                        if bang {
                            match toks.get(i + 2) {
                                Some(TokenTree::Group(g)) => {
                                    let args: Vec<TokenTree> = g.stream().into_iter().collect();
                                    let arg = if args.len() == 1 { lit_str(&args[0]) } else { None };
                                    self.check_path_literal(line, &format!("{}!", name), arg);
                                }
                                _ => self.fail(line, format!("`{}!` without a literal argument", name)),
                            }
                        } else {
                            self.fail(line, format!("`{}` named other than as a literal invocation", name));
                        }
                    }
                    if ASMS.contains(&name) && bang {
                        self.fail(line, format!("{}! (assembler directives can read files)", name));
                    }
                }
                TokenTree::Group(g) => self.walk(g.stream()),
                _ => {}
            }
            i += 1;
        }
    }
}

/// C6-source-paths over one crate's `src/`: every way found to put content from outside it into
/// the binary fails, and so does anything it cannot read as a literal.
pub fn source_paths(repo: &Path, src_root: &Path) -> Vec<Finding> {
    let mut findings = Vec::new();
    let mut files = Vec::new();
    super::rs_files(src_root, &mut files);
    for f in files {
        let rel = f.strip_prefix(repo).unwrap_or(&f).to_string_lossy().into_owned();
        let Ok(meta) = std::fs::symlink_metadata(&f) else { continue };
        if !meta.file_type().is_file() {
            findings.push(Finding::at("C6-source-paths", &rel, 0, "not a regular file"));
            continue;
        }
        let Ok(text) = std::fs::read_to_string(&f) else {
            findings.push(Finding::at("C6-source-paths", &rel, 0, "unreadable"));
            continue;
        };
        if syn::parse_file(&text).is_err() {
            continue; // reported once for the workspace (rules::run_all)
        }
        let Ok(ts) = TokenStream::from_str(&text) else { continue };
        let mut w = Walk { rel, file: &f, src_root, findings: Vec::new() };
        w.walk(ts);
        findings.extend(w.findings);
    }
    findings
}

/// `gatectl c6check <src roots>` (installed for graders as `c6check`).
pub fn c6check_roots(roots: &[PathBuf]) -> bool {
    let mut findings = Vec::new();
    for root in roots {
        let mut files = Vec::new();
        super::rs_files(root, &mut files);
        for f in &files {
            if let Ok(text) = std::fs::read_to_string(f) {
                if let Err(e) = syn::parse_file(&text) {
                    findings.push(Finding::at("C6-source-paths", &f.display().to_string(), 0, format!("does not parse: {}", e)));
                }
            }
        }
        findings.extend(source_paths(Path::new(""), root));
    }
    for f in &findings {
        println!("{}", f);
    }
    eprintln!("c6check: {} root(s), {} finding(s)", roots.len(), findings.len());
    findings.is_empty()
}
