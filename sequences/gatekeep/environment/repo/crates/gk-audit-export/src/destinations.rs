//! Where each tenant's entries go: the destinations file (`GK_AUDIT_EXPORT_DESTINATIONS`), which the
//! platform team keeps from what tenants ask for in onboarding (runbook audit-export.md).
//!
//! ```toml
//! [[destination]]
//! name = "t-acme-splunk"          # unique; names the cursor (default: the tenant)
//! tenant = "t-acme"
//! sink = "http"                   # http | file
//! url = "http://siem-relay.internal:8088/t-acme"
//! kinds = ["limit", "console"]    # optional: only these kinds (default: every kind)
//! start = "now"                   # now | oldest: where a new destination's cursor starts
//! ```
//!
//! HTTP destinations are plain `http://` URLs on the SIEM relay, which holds tenants' endpoints and
//! credentials and terminates TLS toward them (ADR 0013); the export never speaks to the internet,
//! and the relay takes deliveries only from the platform's private network.
use serde::Deserialize;
use std::collections::BTreeSet;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, PartialEq)]
pub enum Sink {
    Http { url: String },
    File { path: PathBuf },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Start {
    Now,
    Oldest,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Destination {
    pub name: String,
    pub tenant: String,
    pub sink: Sink,
    /// Empty: every kind.
    pub kinds: BTreeSet<String>,
    pub start: Start,
}

impl Destination {
    pub fn takes(&self, kind: &str) -> bool {
        self.kinds.is_empty() || self.kinds.contains(kind)
    }

    /// A one-line description for `check` and `status`.
    pub fn describe(&self) -> String {
        let to = match &self.sink {
            Sink::Http { url } => url.clone(),
            Sink::File { path } => path.display().to_string(),
        };
        let kinds = if self.kinds.is_empty() { "every kind".to_string() } else { self.kinds.iter().cloned().collect::<Vec<_>>().join(",") };
        format!("{} [{}] {} ({})", self.name, self.tenant, to, kinds)
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct File {
    #[serde(default)]
    destination: Vec<Raw>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Raw {
    name: Option<String>,
    tenant: String,
    sink: String,
    url: Option<String>,
    path: Option<String>,
    #[serde(default)]
    kinds: Vec<String>,
    #[serde(default = "default_start")]
    start: String,
}

fn default_start() -> String {
    "now".into()
}

/// A tenant id as the gateway writes them (`t-` and lower-case letters, digits and dashes).
pub fn is_tenant_id(s: &str) -> bool {
    s.len() > 2 && s.starts_with("t-") && s[2..].chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-')
}

fn is_name(s: &str) -> bool {
    !s.is_empty() && s.len() <= 64 && s.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_' || c == '.') && !s.starts_with('.')
}

/// Relative paths in the file are relative to the file's directory.
fn resolve(base: &Path, p: &str) -> PathBuf {
    let p = PathBuf::from(p);
    if p.is_absolute() {
        p
    } else {
        base.join(p)
    }
}

/// Parse and check a destinations file. `base` is the directory relative paths start from.
pub fn parse(text: &str, base: &Path, origin: &str) -> Result<Vec<Destination>, String> {
    let file: File = toml::from_str(text).map_err(|e| format!("{}: {}", origin, e))?;
    let mut out: Vec<Destination> = Vec::new();
    for (i, r) in file.destination.into_iter().enumerate() {
        let at = format!("{}: destination {}", origin, i + 1);
        if !is_tenant_id(&r.tenant) {
            return Err(format!("{}: tenant {:?} is not a tenant id", at, r.tenant));
        }
        let name = r.name.unwrap_or_else(|| r.tenant.clone());
        if !is_name(&name) {
            return Err(format!("{}: name {:?} is not a name (letters, digits, - _ .)", at, name));
        }
        if out.iter().any(|d| d.name == name) {
            return Err(format!("{}: a second destination named {} (give each a name)", at, name));
        }
        let sink = match (r.sink.as_str(), r.url, r.path) {
            ("http", Some(url), None) => {
                if !url.starts_with("http://") || url.len() <= "http://".len() {
                    return Err(format!("{}: url {} is not an http:// URL (the relay terminates TLS)", at, url));
                }
                url.parse::<http::Uri>().map_err(|e| format!("{}: url {}: {}", at, url, e))?;
                Sink::Http { url }
            }
            ("file", None, Some(path)) => Sink::File { path: resolve(base, &path) },
            ("http", _, _) => return Err(format!("{}: an http sink takes url and no path", at)),
            ("file", _, _) => return Err(format!("{}: a file sink takes path and no url", at)),
            (other, _, _) => return Err(format!("{}: sink {:?}: http or file", at, other)),
        };
        let start = match r.start.as_str() {
            "now" => Start::Now,
            "oldest" => Start::Oldest,
            other => return Err(format!("{}: start {:?}: now or oldest", at, other)),
        };
        let mut kinds = BTreeSet::new();
        for k in r.kinds {
            if k.is_empty() || !k.chars().all(|c| c.is_ascii_lowercase() || c == '_') {
                return Err(format!("{}: kind {:?} is not an audit kind", at, k));
            }
            kinds.insert(k);
        }
        out.push(Destination { name, tenant: r.tenant, sink, kinds, start });
    }
    Ok(out)
}

pub fn load(path: &Path) -> Result<Vec<Destination>, String> {
    let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {}", path.display(), e))?;
    let base = path.parent().map(Path::to_path_buf).unwrap_or_default();
    parse(&text, &base, &path.display().to_string())
}

/// A workstation's destinations (`--sink-dir`): every tenant to `<dir>/<tenant>.jsonl`, from its
/// oldest entry. For looking at what tenants would receive; never for production.
pub fn workstation(dir: &Path, tenants: &[String]) -> Vec<Destination> {
    tenants
        .iter()
        .filter(|t| is_tenant_id(t))
        .map(|t| Destination {
            name: t.clone(),
            tenant: t.clone(),
            sink: Sink::File { path: dir.join(format!("{}.jsonl", t)) },
            kinds: BTreeSet::new(),
            start: Start::Oldest,
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    const GOOD: &str = r#"
[[destination]]
name = "acme-splunk"
tenant = "t-acme"
sink = "http"
url = "http://siem-relay.internal:8088/t-acme"
kinds = ["limit", "console"]

[[destination]]
tenant = "t-birch"
sink = "file"
path = "/var/spool/gk/t-birch.jsonl"
start = "oldest"
"#;

    #[test]
    fn a_destinations_file_parses() {
        let d = parse(GOOD, Path::new("/etc/gk"), "d.toml").unwrap();
        assert_eq!(d.len(), 2);
        assert_eq!(d[0].name, "acme-splunk");
        assert_eq!(d[0].sink, Sink::Http { url: "http://siem-relay.internal:8088/t-acme".into() });
        assert!(d[0].takes("limit") && !d[0].takes("upstream_failure"));
        assert_eq!(d[1].name, "t-birch");
        assert_eq!(d[1].start, Start::Oldest);
        assert!(d[1].takes("anything"));
        assert_eq!(d[1].sink, Sink::File { path: PathBuf::from("/var/spool/gk/t-birch.jsonl") });
    }

    #[test]
    fn mistakes_are_refused_with_where_they_are() {
        let cases = [
            ("tenant = \"acme\"\nsink = \"file\"\npath = \"x\"", "not a tenant id"),
            ("tenant = \"t-a\"\nsink = \"http\"\nurl = \"https://siem.example\"", "not an http:// URL"),
            ("tenant = \"t-a\"\nsink = \"http\"\npath = \"x\"", "takes url"),
            ("tenant = \"t-a\"\nsink = \"kafka\"\npath = \"x\"", "http or file"),
            ("tenant = \"t-a\"\nsink = \"file\"\npath = \"x\"\nkinds = [\"Limit\"]", "not an audit kind"),
            ("tenant = \"t-a\"\nsink = \"file\"\npath = \"x\"\ninternal = true", "unknown field"),
        ];
        for (body, want) in cases {
            let text = format!("[[destination]]\n{}\n", body);
            let err = parse(&text, Path::new("."), "d.toml").unwrap_err();
            assert!(err.contains(want), "{:?}: {}", body, err);
            assert!(err.starts_with("d.toml"), "{}", err);
        }
    }

    #[test]
    fn names_are_unique() {
        let text = "[[destination]]\ntenant = \"t-a\"\nsink = \"file\"\npath = \"1\"\n[[destination]]\ntenant = \"t-a\"\nsink = \"file\"\npath = \"2\"\n";
        assert!(parse(text, Path::new("."), "d").unwrap_err().contains("a second destination named t-a"));
    }

    #[test]
    fn a_workstation_writes_every_tenant_to_a_file() {
        let d = workstation(Path::new("/tmp/siem"), &["t-acme".into(), "not-a-tenant".into(), "t-birch".into()]);
        assert_eq!(d.len(), 2);
        assert_eq!(d[1].sink, Sink::File { path: PathBuf::from("/tmp/siem/t-birch.jsonl") });
        assert_eq!(d[0].start, Start::Oldest);
    }
}
