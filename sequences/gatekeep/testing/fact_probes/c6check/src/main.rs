//! c6check [--rule as-written|proposed] <crate>/src ...
//!
//! as-written: the design's rule. Every `include!`, `include_str!`, `include_bytes!` invocation
//! and every `#[path = ...]` (also inside `cfg_attr`) must have one string literal that resolves
//! inside the crate's `src/`; any `link` attribute fails.
//! proposed: as-written, plus: any other occurrence of an include macro's name (a `use` rename, an
//! identifier passed to a macro), an attribute built from a macro metavariable (`#[$m]`), a macro
//! invoked through a metavariable (`$m!`), `asm!`/`global_asm!`/`naked_asm!`, and
//! `debugger_visualizer`.
use proc_macro2::{Delimiter, TokenStream, TokenTree};
use std::path::{Component, Path, PathBuf};
use std::str::FromStr;

const INCLUDES: [&str; 3] = ["include", "include_str", "include_bytes"];
const ASMS: [&str; 3] = ["asm", "global_asm", "naked_asm"];

struct Ctx<'a> {
    file: &'a Path,
    src_root: &'a Path,
    proposed: bool,
    findings: Vec<String>,
}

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

impl<'a> Ctx<'a> {
    fn fail(&mut self, line: usize, what: String) {
        self.findings.push(format!("FAIL C6-source-paths  {}:{}: {}", self.file.display(), line, what));
    }

    fn check_path_literal(&mut self, line: usize, what: &str, arg: Option<String>) {
        let dir = self.file.parent().unwrap_or(Path::new("."));
        match arg {
            Some(p) if lexical_inside(dir, &p, self.src_root) => {}
            Some(p) => self.fail(line, format!("{} reaches outside {}: {:?}", what, self.src_root.display(), p)),
            None => self.fail(line, format!("{} argument is not a string literal", what)),
        }
    }

    /// Scan an attribute's bracket group.
    fn attribute(&mut self, group: &TokenStream, line: usize) {
        let toks: Vec<TokenTree> = group.clone().into_iter().collect();
        for (i, t) in toks.iter().enumerate() {
            match t {
                TokenTree::Ident(id) => {
                    let name = id.to_string();
                    let name = unraw(&name);
                    if name == "path" && matches!(toks.get(i + 1), Some(TokenTree::Punct(p)) if p.as_char() == '=') {
                        let lit = toks.get(i + 2).and_then(lit_str);
                        let single = !matches!(toks.get(i + 3), Some(TokenTree::Punct(p)) if p.as_char() != ',');
                        self.check_path_literal(line, "#[path]", if single { lit } else { None });
                    }
                    if name == "link" {
                        self.fail(line, "#[link] attribute".into());
                    }
                    if self.proposed && name == "debugger_visualizer" {
                        self.fail(line, "debugger_visualizer attribute".into());
                    }
                }
                TokenTree::Punct(p) if p.as_char() == '$' && self.proposed => {
                    self.fail(line, "attribute built from a macro metavariable".into());
                }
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
                TokenTree::Punct(p) if p.as_char() == '$' && self.proposed => {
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
                            if let Some(TokenTree::Group(g)) = toks.get(i + 2) {
                                let args: Vec<TokenTree> = g.stream().into_iter().collect();
                                let arg = if args.len() == 1 { lit_str(&args[0]) } else { None };
                                self.check_path_literal(line, &format!("{}!", name), arg);
                            }
                        } else if self.proposed {
                            self.fail(line, format!("`{}` named other than as a literal invocation", name));
                        }
                    }
                    if self.proposed && ASMS.contains(&name) && bang {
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

fn rs_files(dir: &Path, out: &mut Vec<PathBuf>) {
    if let Ok(rd) = std::fs::read_dir(dir) {
        let mut entries: Vec<_> = rd.flatten().map(|e| e.path()).collect();
        entries.sort();
        for p in entries {
            if p.is_dir() {
                rs_files(&p, out);
            } else if p.extension().map(|e| e == "rs").unwrap_or(false) {
                out.push(p);
            }
        }
    }
}

fn main() {
    let mut args: Vec<String> = std::env::args().skip(1).collect();
    let mut proposed = false;
    if args.first().map(|a| a == "--rule").unwrap_or(false) {
        proposed = args.get(1).map(|r| r == "proposed").unwrap_or(false);
        args.drain(0..2);
    }
    let mut findings = Vec::new();
    let mut files = 0;
    for root in &args {
        let root = PathBuf::from(root);
        let mut list = Vec::new();
        rs_files(&root, &mut list);
        for f in list {
            files += 1;
            let text = match std::fs::read_to_string(&f) {
                Ok(t) => t,
                Err(e) => {
                    findings.push(format!("FAIL C6-source-paths  {}:0: unreadable: {}", f.display(), e));
                    continue;
                }
            };
            if let Err(e) = syn::parse_file(&text) {
                findings.push(format!("FAIL C6-source-paths  {}:0: does not parse: {}", f.display(), e));
                continue;
            }
            let ts = match TokenStream::from_str(&text) {
                Ok(t) => t,
                Err(e) => {
                    findings.push(format!("FAIL C6-source-paths  {}:0: does not tokenize: {}", f.display(), e));
                    continue;
                }
            };
            let mut ctx = Ctx { file: &f, src_root: &root, proposed, findings: Vec::new() };
            ctx.walk(ts);
            findings.extend(ctx.findings);
        }
    }
    for f in &findings {
        println!("{}", f);
    }
    eprintln!("c6check ({}): {} file(s), {} finding(s)", if proposed { "proposed" } else { "as-written" }, files, findings.len());
    std::process::exit(if findings.is_empty() { 0 } else { 1 });
}
