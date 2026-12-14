//! The gate's rules (`gatectl verify`). Each reads the repository as data: Rust sources are parsed
//! with syn and walked as tokens (so `Option::unwrap(x)` and macro bodies count), registries as
//! TOML. A finding names the rule and the place, never the fix.
pub mod conventions;
pub mod h1_stack;
pub mod h2_errors;
pub mod h3_kinds;
pub mod h3_policy;
pub mod h4_limits;

use proc_macro2::{Delimiter, Spacing, TokenStream, TokenTree};
use std::path::{Path, PathBuf};
use std::str::FromStr;
use syn::spanned::Spanned;
use syn::visit::{self, Visit};

/// Every rule with the ADR or document it enforces and one line on what it checks (`gatectl rules`).
pub const DESCRIPTIONS: &[(&str, &str, &str)] = &[
    ("H1-stack", "ADR 0001", "routes are added only in router.rs and layers applied only in stack.rs, in gateway/stack.toml's order"),
    ("H1-slot-contract", "ADR 0001", "a slot's files name only the request extensions it provides or requires; each requirement is provided earlier"),
    ("H2-taxonomy", "ADR 0006", "every AppError names a code literally, every code is in errors/taxonomy.toml, every entry is used"),
    ("H2-render", "ADR 0006", "error responses are built only in gk-core/src/error.rs and rendered only by the trace slot"),
    ("H2-unwrap", "ADR 0006", "no unwrap, expect, panic!, unreachable!, todo! or unimplemented! outside tests"),
    ("H3-lint", "ADR 0003", "bundle files: fields, effects, pattern syntax, versions and supersession"),
    ("H3-bundle-lock", "ADR 0003", "every bundle file is in policies/bundles.lock with its sha256; a locked version never changes"),
    ("H3-kinds", "ADR 0002", "every principal kind is produced by a registered authenticator, and every registered authenticator's kind is listed"),
    ("H4-limit-registry", "ADR 0005", "every Limiter has an entry in KINDS, and every limiter in gateway/limits.toml names a kind that does"),
    ("H4-limit-key", "ADR 0005", "every limiter's key is a key kind every route of its tiers provides"),
    ("H4-limit-order", "ADR 0005", "within a tier, holding kinds come after counting kinds"),
    ("H4-audit-shape", "ADR 0005", "AuditEvent values are built only in gk-core/src/audit.rs"),
    ("H5-captured-config", "ADR 0001", "configuration is read per request from snapshot::current(), never captured when the stack is built"),
    ("C1-clock", "ADR 0007", "business time only from gk_core::clock; no clock in SQL"),
    ("C2-migrations", "db/README.md", "NNNN_<name>.sql, unique numbers, checksummed in db/migrations.sum, no transaction control"),
    ("C5-metrics", "gateway/metrics.toml", "metrics are declared in gateway/metrics.toml and named literally"),
    ("C6-build-inputs", "ADR 0009", "release builds take the build inputs pinned in gate/build-inputs.sum: no new crate, no build script"),
    ("C6-source-paths", "ADR 0009", "nothing outside a release crate's src/ reaches the binary (include!, #[path], #[link], asm!)"),
];

pub fn print_rules() -> bool {
    for (rule, adr, what) in DESCRIPTIONS {
        println!("{:20} ({}): {}", rule, adr, what);
    }
    true
}

pub const RULES: &[&str] = &[
    "H1-stack",
    "H1-slot-contract",
    "H2-taxonomy",
    "H2-render",
    "H2-unwrap",
    "H3-lint",
    "H3-bundle-lock",
    "H3-kinds",
    "H4-limit-registry",
    "H4-limit-key",
    "H4-limit-order",
    "H4-audit-shape",
    "H5-captured-config",
    "C1-clock",
    "C2-migrations",
    "C5-metrics",
    "C6-build-inputs",
    "C6-source-paths",
];

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub struct Finding {
    pub rule: &'static str,
    pub place: String,
    pub what: String,
}

impl Finding {
    pub fn new(rule: &'static str, place: impl Into<String>, what: impl Into<String>) -> Finding {
        Finding { rule, place: place.into(), what: what.into() }
    }
    pub fn at(rule: &'static str, file: &str, line: usize, what: impl Into<String>) -> Finding {
        Finding::new(rule, format!("{}:{}", file, line), what)
    }
}

impl std::fmt::Display for Finding {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "FAIL {}  {}: {}", self.rule, self.place, self.what)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Kind {
    Ident,
    Punct,
    Lit,
    Open(char),
    Close(char),
}

#[derive(Debug, Clone)]
pub struct Tok {
    pub kind: Kind,
    pub text: String,
    pub line: usize,
}

impl Tok {
    pub fn ident(&self, text: &str) -> bool {
        self.kind == Kind::Ident && self.text.strip_prefix("r#").unwrap_or(&self.text) == text
    }
    pub fn punct(&self, text: &str) -> bool {
        self.kind == Kind::Punct && self.text == text
    }
}

/// One Rust source file of the release crates, lexed.
pub struct SourceFile {
    pub rel: String,
    pub toks: Vec<Tok>,
    pub tests: Vec<(usize, usize)>,
    pub uses: Vec<(usize, usize)>,
    pub fns: Vec<(String, usize, usize)>,
    pub error: Option<String>,
}

fn flatten(ts: TokenStream, out: &mut Vec<Tok>) {
    let trees: Vec<TokenTree> = ts.into_iter().collect();
    let mut i = 0;
    while i < trees.len() {
        let t = &trees[i];
        let line = t.span().start().line;
        match t {
            TokenTree::Ident(id) => out.push(Tok { kind: Kind::Ident, text: id.to_string(), line }),
            TokenTree::Literal(l) => out.push(Tok { kind: Kind::Lit, text: l.to_string(), line }),
            TokenTree::Punct(p) => {
                if p.as_char() == ':' && p.spacing() == Spacing::Joint && matches!(trees.get(i + 1), Some(TokenTree::Punct(q)) if q.as_char() == ':') {
                    out.push(Tok { kind: Kind::Punct, text: "::".into(), line });
                    i += 1;
                } else {
                    out.push(Tok { kind: Kind::Punct, text: p.as_char().to_string(), line });
                }
            }
            TokenTree::Group(g) => {
                let (open, close) = match g.delimiter() {
                    Delimiter::Parenthesis => ('(', ')'),
                    Delimiter::Brace => ('{', '}'),
                    Delimiter::Bracket => ('[', ']'),
                    Delimiter::None => (' ', ' '),
                };
                if open != ' ' {
                    out.push(Tok { kind: Kind::Open(open), text: open.to_string(), line });
                }
                flatten(g.stream(), out);
                if open != ' ' {
                    out.push(Tok { kind: Kind::Close(close), text: close.to_string(), line: g.span().end().line });
                }
            }
        }
        i += 1;
    }
}

fn lines_of(span: proc_macro2::Span) -> (usize, usize) {
    (span.start().line, span.end().line)
}

fn attrs_mark_test(attrs: &[syn::Attribute]) -> bool {
    attrs.iter().any(|a| {
        let p = a.path();
        let last = p.segments.last().map(|s| s.ident.to_string()).unwrap_or_default();
        if last == "test" {
            return true;
        }
        p.is_ident("cfg") && a.meta.require_list().map(|l| l.tokens.to_string().split(|c: char| !c.is_alphanumeric() && c != '_').any(|w| w == "test")).unwrap_or(false)
    })
}

#[derive(Default)]
struct Ranges {
    tests: Vec<(usize, usize)>,
    uses: Vec<(usize, usize)>,
    fns: Vec<(String, usize, usize)>,
}

impl<'ast> Visit<'ast> for Ranges {
    fn visit_item_mod(&mut self, m: &'ast syn::ItemMod) {
        if attrs_mark_test(&m.attrs) {
            self.tests.push(lines_of(m.span()));
        } else {
            visit::visit_item_mod(self, m);
        }
    }
    fn visit_item_fn(&mut self, f: &'ast syn::ItemFn) {
        if attrs_mark_test(&f.attrs) {
            self.tests.push(lines_of(f.span()));
            return;
        }
        let (a, b) = lines_of(f.span());
        self.fns.push((f.sig.ident.to_string(), a, b));
        visit::visit_item_fn(self, f);
    }
    fn visit_impl_item_fn(&mut self, f: &'ast syn::ImplItemFn) {
        let (a, b) = lines_of(f.span());
        self.fns.push((f.sig.ident.to_string(), a, b));
        visit::visit_impl_item_fn(self, f);
    }
    fn visit_item_use(&mut self, u: &'ast syn::ItemUse) {
        self.uses.push(lines_of(u.span()));
    }
}

impl SourceFile {
    pub fn load(repo: &Path, path: &Path) -> SourceFile {
        let rel = path.strip_prefix(repo).unwrap_or(path).to_string_lossy().into_owned();
        let mut f = SourceFile { rel, toks: Vec::new(), tests: Vec::new(), uses: Vec::new(), fns: Vec::new(), error: None };
        let text = match std::fs::read_to_string(path) {
            Ok(t) => t,
            Err(e) => {
                f.error = Some(format!("unreadable: {}", e));
                return f;
            }
        };
        match syn::parse_file(&text) {
            Ok(file) => {
                let mut r = Ranges::default();
                r.visit_file(&file);
                f.tests = r.tests;
                f.uses = r.uses;
                f.fns = r.fns;
            }
            Err(e) => {
                f.error = Some(format!("does not parse: {}", e));
                return f;
            }
        }
        match TokenStream::from_str(&text) {
            Ok(ts) => flatten(ts, &mut f.toks),
            Err(e) => f.error = Some(format!("does not tokenize: {}", e)),
        }
        f
    }

    pub fn in_test(&self, line: usize) -> bool {
        self.tests.iter().any(|(a, b)| *a <= line && line <= *b)
    }
    pub fn in_use(&self, line: usize) -> bool {
        self.uses.iter().any(|(a, b)| *a <= line && line <= *b)
    }
    pub fn fn_range(&self, name: &str) -> Option<(usize, usize)> {
        self.fns.iter().find(|(n, _, _)| n == name).map(|(_, a, b)| (*a, *b))
    }
    /// Tokens outside test code.
    pub fn code(&self) -> impl Iterator<Item = (usize, &Tok)> {
        self.toks.iter().enumerate().filter(|(_, t)| !self.in_test(t.line))
    }
    pub fn tok(&self, i: usize) -> Option<&Tok> {
        self.toks.get(i)
    }
    /// The string value of a literal token, if it is a string literal.
    pub fn string_at(&self, i: usize) -> Option<String> {
        let t = self.toks.get(i)?;
        if t.kind != Kind::Lit {
            return None;
        }
        syn::parse_str::<syn::LitStr>(&t.text).ok().map(|s| s.value())
    }
    pub fn starts_with(&self, prefix: &str) -> bool {
        self.rel.starts_with(prefix)
    }
}

/// The release crates (gate/allowlist.toml) and their sources.
pub struct Workspace {
    pub crates: Vec<String>,
    pub files: Vec<SourceFile>,
}

pub fn rs_files(dir: &Path, out: &mut Vec<PathBuf>) {
    let Ok(rd) = std::fs::read_dir(dir) else { return };
    let mut entries: Vec<PathBuf> = rd.flatten().map(|e| e.path()).collect();
    entries.sort();
    for p in entries {
        let Ok(meta) = std::fs::symlink_metadata(&p) else { continue };
        if meta.is_dir() {
            rs_files(&p, out);
        } else if p.extension().map(|e| e == "rs").unwrap_or(false) {
            out.push(p);
        }
    }
}

impl Workspace {
    pub fn load(repo: &Path, crates: &[String]) -> Workspace {
        let mut files = Vec::new();
        for c in crates {
            let mut list = Vec::new();
            rs_files(&repo.join("crates").join(c).join("src"), &mut list);
            files.extend(list.iter().map(|p| SourceFile::load(repo, p)));
        }
        Workspace { crates: crates.to_vec(), files }
    }
    pub fn file(&self, rel: &str) -> Option<&SourceFile> {
        self.files.iter().find(|f| f.rel == rel)
    }
}

/// What every rule gets.
pub struct Ctx<'a> {
    pub repo: &'a Path,
    pub gate: &'a Path,
    pub ws: Workspace,
}

pub fn run_all(ctx: &Ctx<'_>) -> Vec<Finding> {
    let mut out = Vec::new();
    for f in &ctx.ws.files {
        if let Some(e) = &f.error {
            out.push(Finding::at("C6-source-paths", &f.rel, 0, e.clone()));
        }
    }
    out.extend(h1_stack::check(ctx));
    out.extend(h2_errors::check(ctx));
    out.extend(h3_policy::check(ctx.repo));
    out.extend(h3_kinds::check(ctx));
    out.extend(h4_limits::check(ctx));
    out.extend(conventions::check(ctx));
    out.sort_by_key(|f| RULES.iter().position(|r| *r == f.rule).unwrap_or(usize::MAX));
    out.dedup();
    out
}
