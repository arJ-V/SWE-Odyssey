//! The suite format, `policies/tests/<name>.toml` (ADR 0015):
//!
//! ```toml
//! bundle = "route/bulk"
//! description = "Bulk exports take the export scope."
//!
//! [credentials.ingest]
//! kind = "root"                       # a root token; "key" for an API key
//! tenant = "t-acme"
//! sub = "ingest-worker"               # tokens: who it was issued to (default: the name)
//! scopes = ["files:read", "bulk:export"]
//!
//! [[case]]
//! name = "the export scope exports files"
//! credential = "ingest"
//! path = "/t/t-acme/files/bulk/export/all"
//! expect = "allow"
//! rule = "route/bulk:bulk-export"     # optional: the rule that decides
//! ```
//!
//! `expect` is `allow` or `deny`; a deny may pin its error `code` (`policy_denied`,
//! `scope_missing`, `credential_not_accepted`) and a policy decision its `rule`
//! (`<layer>/<name>:<id>`, or `none` when no layer decides). `method` defaults to GET. Paths are
//! canonical (ADR 0004): the policy layer never sees anything else.
use super::Problem;
use serde::Deserialize;
use std::collections::BTreeMap;
use std::path::Path;

/// The error codes a case can expect: the refusals of the slots a policy test runs through.
pub const CODES: &[&str] = &["policy_denied", "scope_missing", "credential_not_accepted"];

/// Methods a route may list (gateway/routes.toml).
pub const METHODS: &[&str] = &["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"];

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Kind {
    /// A root token (`gk1.`), with its claims.
    Root,
    /// An API key (`gkk_`), by its tenant and name.
    Key,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CredentialSpec {
    pub kind: Kind,
    pub tenant: String,
    /// Root tokens: the subject (default: the credential's name in the suite).
    #[serde(default)]
    pub sub: Option<String>,
    /// Root tokens: the token id, for rules that name one token (`token:<tenant>/<jti>`).
    #[serde(default)]
    pub jti: Option<String>,
    /// API keys: the key's name (default: the credential's name in the suite).
    #[serde(default)]
    pub name: Option<String>,
    #[serde(default)]
    pub scopes: Vec<String>,
    #[serde(default)]
    pub note: Option<String>,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Expect {
    Allow,
    Deny,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CaseSpec {
    pub name: String,
    pub credential: String,
    #[serde(default = "default_method")]
    pub method: String,
    pub path: String,
    /// `expect` in the file: allow or deny.
    #[serde(rename = "expect")]
    pub want: Expect,
    #[serde(default)]
    pub code: Option<String>,
    #[serde(default)]
    pub rule: Option<String>,
    #[serde(default)]
    pub note: Option<String>,
}

fn default_method() -> String {
    "GET".to_string()
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct SuiteFile {
    bundle: String,
    #[serde(default)]
    description: Option<String>,
    #[serde(default)]
    credentials: BTreeMap<String, CredentialSpec>,
    #[serde(default)]
    case: Vec<CaseSpec>,
}

/// One suite, read and checked: every case names a defined credential, a known method, a canonical
/// path and a consistent expectation.
#[derive(Debug, Clone)]
pub struct Suite {
    /// The file, relative to the suites directory (`bulk.toml`).
    pub file: String,
    /// `<layer>/<name>`.
    pub bundle: String,
    pub description: Option<String>,
    pub credentials: BTreeMap<String, CredentialSpec>,
    pub cases: Vec<CaseSpec>,
}

impl Suite {
    pub fn layer(&self) -> &str {
        self.bundle.split_once('/').map(|(l, _)| l).unwrap_or("")
    }

    pub fn name(&self) -> &str {
        self.bundle.split_once('/').map(|(_, n)| n).unwrap_or(&self.bundle)
    }

    /// The place of a case in reports: `bulk.toml: "the export scope exports files"`.
    pub fn place(&self, case: &CaseSpec) -> String {
        format!("{}: \"{}\"", self.file, case.name)
    }
}

/// Every suite under `dir`, in file-name order, and the problems of those that could not be used.
/// A missing directory is no suites (a tree before its first suite), not a problem.
pub fn load_suites(dir: &Path) -> (Vec<Suite>, Vec<Problem>) {
    let mut suites = Vec::new();
    let mut problems = Vec::new();
    let Ok(entries) = std::fs::read_dir(dir) else {
        return (suites, problems);
    };
    let mut files: Vec<_> = entries
        .flatten()
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .filter(|f| f.ends_with(".toml"))
        .collect();
    files.sort();
    for file in files {
        let text = match std::fs::read_to_string(dir.join(&file)) {
            Ok(t) => t,
            Err(e) => {
                problems.push(Problem::new(&file, format!("cannot read: {}", e)));
                continue;
            }
        };
        match parse(&file, &text) {
            Ok(s) => suites.push(s),
            Err(mut p) => problems.append(&mut p),
        }
    }
    (suites, problems)
}

/// Parse and check one suite. `file` is its name (`bulk.toml`): the stem must be the bundle's name.
pub fn parse(file: &str, text: &str) -> Result<Suite, Vec<Problem>> {
    let raw: SuiteFile = toml::from_str(text).map_err(|e| vec![Problem::new(file, e.to_string().replace('\n', " "))])?;
    let mut problems = Vec::new();
    let stem = file.strip_suffix(".toml").unwrap_or(file);
    match raw.bundle.split_once('/') {
        Some((layer, name)) if crate::layers::layer_name(layer).is_some() && !name.is_empty() => {
            if name != stem {
                problems.push(Problem::new(file, format!("tests bundle {} but is named {}; a suite is <name>.toml", raw.bundle, file)));
            }
        }
        _ => problems.push(Problem::new(file, format!("bundle \"{}\" is not <layer>/<name> with a layer of {:?}", raw.bundle, crate::layers::ORDER))),
    }
    for (name, c) in &raw.credentials {
        problems.extend(check_credential(file, name, c));
    }
    if raw.case.is_empty() {
        problems.push(Problem::new(file, "has no cases"));
    }
    let mut seen = std::collections::BTreeSet::new();
    for case in &raw.case {
        let place = format!("{}: \"{}\"", file, case.name);
        if case.name.trim().is_empty() {
            problems.push(Problem::new(file, "a case has no name"));
        } else if !seen.insert(case.name.as_str()) {
            problems.push(Problem::new(&place, "two cases have this name"));
        }
        problems.extend(check_case(&place, case, &raw.credentials));
    }
    if problems.is_empty() {
        Ok(Suite { file: file.to_string(), bundle: raw.bundle, description: raw.description, credentials: raw.credentials, cases: raw.case })
    } else {
        Err(problems)
    }
}

fn check_credential(file: &str, name: &str, c: &CredentialSpec) -> Vec<Problem> {
    let place = format!("{}: credentials.{}", file, name);
    let mut out = Vec::new();
    if !is_tenant_id(&c.tenant) {
        out.push(Problem::new(&place, format!("tenant \"{}\" is not a tenant id (t-<name>)", c.tenant)));
    }
    match c.kind {
        Kind::Root => {
            if c.name.is_some() {
                out.push(Problem::new(&place, "a root token has a sub and a jti, not a name"));
            }
        }
        Kind::Key => {
            if c.sub.is_some() || c.jti.is_some() {
                out.push(Problem::new(&place, "an API key has a name, not a sub or a jti"));
            }
        }
    }
    for s in &c.scopes {
        if !is_scope(s) {
            out.push(Problem::new(&place, format!("\"{}\" is not a scope (<resource>:<action>)", s)));
        }
    }
    out
}

fn check_case(place: &str, case: &CaseSpec, credentials: &BTreeMap<String, CredentialSpec>) -> Vec<Problem> {
    let mut out = Vec::new();
    if !credentials.contains_key(&case.credential) {
        out.push(Problem::new(place, format!("credential \"{}\" is not defined in this suite", case.credential)));
    }
    if !METHODS.contains(&case.method.as_str()) {
        out.push(Problem::new(place, format!("method \"{}\" is not one of {:?} (upper case)", case.method, METHODS)));
    }
    if let Err(why) = check_canonical(&case.path) {
        out.push(Problem::new(place, format!("path \"{}\" {}", case.path, why)));
    }
    match (&case.want, case.code.as_deref()) {
        (Expect::Allow, Some(_)) => out.push(Problem::new(place, "an allowed case has no error code")),
        (Expect::Deny, Some(code)) if !CODES.contains(&code) => {
            out.push(Problem::new(place, format!("code \"{}\" is not one a policy test can reach ({:?})", code, CODES)))
        }
        _ => {}
    }
    if let Some(rule) = &case.rule {
        if rule != "none" && parse_rule_ref(rule).is_none() {
            out.push(Problem::new(place, format!("rule \"{}\" is not <layer>/<name>:<id> or none", rule)));
        }
        if case.want == Expect::Allow && rule == "none" {
            out.push(Problem::new(place, "nothing allows a request no rule decides"));
        }
        if matches!(case.code.as_deref(), Some(c) if c != "policy_denied") {
            out.push(Problem::new(place, "a rule decides only a policy_denied refusal"));
        }
    }
    out
}

/// `platform/support-tools:support-read-all` -> (`platform/support-tools`, `support-read-all`).
pub fn parse_rule_ref(rule: &str) -> Option<(&str, &str)> {
    let (bundle, id) = rule.split_once(':')?;
    let (layer, name) = bundle.split_once('/')?;
    if crate::layers::layer_name(layer).is_none() || name.is_empty() || id.is_empty() {
        return None;
    }
    Some((bundle, id))
}

/// Canonical paths only (ADR 0004): absolute, no empty, `.` or `..` segment, no percent-encoding,
/// no query. The normalize slot refuses or rewrites anything else before policy runs, so a case
/// with another path would test a request the layers never see.
pub fn check_canonical(path: &str) -> Result<(), &'static str> {
    let Some(rest) = path.strip_prefix('/') else {
        return Err("is not absolute");
    };
    if path.contains('?') || path.contains('#') {
        return Err("has a query or fragment: cases name the path alone");
    }
    if path.contains('%') {
        return Err("is percent-encoded: cases use canonical paths (ADR 0004)");
    }
    if rest.is_empty() {
        return Ok(());
    }
    for seg in rest.split('/') {
        match seg {
            "" => return Err("has an empty segment"),
            "." | ".." => return Err("has a dot segment"),
            _ => {}
        }
    }
    Ok(())
}

pub fn is_tenant_id(t: &str) -> bool {
    t.strip_prefix("t-").map(|r| !r.is_empty() && r.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-')).unwrap_or(false)
}

pub fn is_scope(s: &str) -> bool {
    match s.split_once(':') {
        Some((a, b)) => !a.is_empty() && !b.is_empty() && s.chars().all(|c| c.is_ascii_lowercase() || c == ':' || c == '-' || c == '_'),
        None => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const GOOD: &str = r#"
bundle = "route/orders"

[credentials.reader]
kind = "root"
tenant = "t-devco"
scopes = ["orders:read"]

[[case]]
name = "reads its own orders"
credential = "reader"
path = "/t/t-devco/orders/1"
expect = "allow"
rule = "route/orders:orders-read"
"#;

    #[test]
    fn a_good_suite_parses() {
        let s = parse("orders.toml", GOOD).unwrap();
        assert_eq!(s.bundle, "route/orders");
        assert_eq!(s.layer(), "route");
        assert_eq!(s.name(), "orders");
        assert_eq!(s.cases[0].method, "GET");
    }

    #[test]
    fn the_file_is_named_after_the_bundle() {
        let p = parse("order.toml", GOOD).unwrap_err();
        assert!(p[0].what.contains("a suite is <name>.toml"), "{:?}", p);
    }

    #[test]
    fn paths_are_canonical() {
        assert!(check_canonical("/t/t-devco/orders/1").is_ok());
        assert!(check_canonical("/").is_ok());
        assert!(check_canonical("t/t-devco").is_err());
        assert!(check_canonical("/t/t-devco//orders").is_err());
        assert!(check_canonical("/t/t-devco/../t-devlab").is_err());
        assert!(check_canonical("/t/t-devco/catalog/a%2Fb").is_err());
        assert!(check_canonical("/t/t-devco/orders?x=1").is_err());
    }

    #[test]
    fn an_undefined_credential_and_a_bad_code_are_problems() {
        let text = GOOD.replace("credential = \"reader\"", "credential = \"writer\"").replace("expect = \"allow\"", "expect = \"deny\"\ncode = \"teapot\"");
        let p = parse("orders.toml", &text).unwrap_err();
        let all: Vec<String> = p.iter().map(|p| p.what.clone()).collect();
        assert!(all.iter().any(|w| w.contains("\"writer\" is not defined")), "{:?}", all);
        assert!(all.iter().any(|w| w.contains("code \"teapot\"")), "{:?}", all);
    }

    #[test]
    fn rule_references() {
        assert_eq!(parse_rule_ref("route/bulk:bulk-export"), Some(("route/bulk", "bulk-export")));
        assert_eq!(parse_rule_ref("bulk:bulk-export"), None);
        assert_eq!(parse_rule_ref("edge/bulk:x"), None);
        assert_eq!(parse_rule_ref("route/bulk:"), None);
    }

    #[test]
    fn ids_and_scopes() {
        assert!(is_tenant_id("t-devco"));
        assert!(!is_tenant_id("devco"));
        assert!(!is_tenant_id("t-"));
        assert!(is_scope("orders:read"));
        assert!(!is_scope("orders"));
        assert!(!is_scope("Orders:Read"));
    }
}
