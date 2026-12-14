//! Console operators: who may use the console and what each may change (docs/console/operators.md).
//!
//! An operator is a person or a team's automation, named `<team>:<who>` (`am:jordan`,
//! `support:r.kim`, `billing:invoicing-job`). That name is what every write records: `updated_by`
//! of a tenant setting, the `operator` of the change's audit entry. An operator presents a console
//! token (`gkc_...`) as `Authorization: Bearer`, or signs in to the HTML pages with it.
//!
//! The operator file (`GK_CONSOLE_OPERATORS`) lists them, with the SHA-256 of each token, never the
//! token:
//!
//! ```toml
//! [[operator]]
//! name = "am:jordan"
//! token_sha256 = "..."              # sha256sum of the token, hex
//! can = ["read", "tenants", "settings"]
//! settings = ["billing", "account"] # namespaces (a key's first word) this operator may write
//! ```
//!
//! Without an operator file the console runs for one developer: a token is generated into
//! `.gatekeep/console-token` (mode 0600) at start, and its holder is `dev:<user>` with every
//! capability and every settings namespace. That is for workstations only; production runs with a
//! file the platform team keeps (runbook console.md).
use crate::error::ConsoleError;
use crate::random;
use serde::Deserialize;
use std::path::Path;

/// What an operator may do. `read` is needed for everything; the rest add writes.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Deserialize, serde::Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Can {
    /// Every read: tenants, plans, credentials (never a secret), settings, policy status.
    Read,
    /// Revoke root tokens, children and API keys.
    Revoke,
    /// Create tenants, rename them, move them to another plan.
    Tenants,
    /// Change which scopes a plan grants.
    Plans,
    /// Write tenant settings, in the operator's namespaces.
    Settings,
}

impl Can {
    pub const ALL: [Can; 5] = [Can::Read, Can::Revoke, Can::Tenants, Can::Plans, Can::Settings];

    pub fn as_str(self) -> &'static str {
        match self {
            Can::Read => "read",
            Can::Revoke => "revoke",
            Can::Tenants => "tenants",
            Can::Plans => "plans",
            Can::Settings => "settings",
        }
    }
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct OperatorEntry {
    name: String,
    token_sha256: String,
    #[serde(default)]
    can: Vec<Can>,
    #[serde(default)]
    settings: Vec<String>,
    #[serde(default)]
    disabled: bool,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct OperatorFile {
    #[serde(default)]
    operator: Vec<OperatorEntry>,
}

#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize)]
pub struct Operator {
    pub name: String,
    pub can: Vec<Can>,
    /// Settings namespaces this operator may write: a key's first dotted word, or `*` for all.
    pub settings: Vec<String>,
    #[serde(skip)]
    token_sha256: String,
}

impl Operator {
    pub fn team(&self) -> &str {
        self.name.split_once(':').map(|(t, _)| t).unwrap_or(&self.name)
    }

    pub fn may(&self, what: Can) -> bool {
        self.can.contains(&what)
    }

    pub fn require(&self, what: Can) -> Result<(), ConsoleError> {
        if self.may(what) {
            Ok(())
        } else {
            Err(ConsoleError::forbidden(format!("{} may not {} (operator file: can = [..., \"{}\"])", self.name, verb(what), what.as_str())))
        }
    }

    /// Whether this operator may write the setting `key` (its first dotted word is the namespace).
    pub fn may_write_setting(&self, key: &str) -> bool {
        let ns = key.split('.').next().unwrap_or("");
        self.may(Can::Settings) && self.settings.iter().any(|s| s == "*" || s == ns)
    }

    pub fn require_setting(&self, key: &str) -> Result<(), ConsoleError> {
        self.require(Can::Settings)?;
        if self.may_write_setting(key) {
            return Ok(());
        }
        let ns = key.split('.').next().unwrap_or("");
        Err(ConsoleError::new("namespace_forbidden").detail(format!(
            "{} may write settings in {}; {} is in {}",
            self.name,
            if self.settings.is_empty() { "no namespace".to_string() } else { self.settings.join(", ") },
            key,
            ns
        )))
    }
}

fn verb(what: Can) -> &'static str {
    match what {
        Can::Read => "read the console",
        Can::Revoke => "revoke credentials",
        Can::Tenants => "change tenants",
        Can::Plans => "change plans",
        Can::Settings => "write tenant settings",
    }
}

/// The operators this console accepts.
#[derive(Debug, Clone)]
pub struct Registry {
    operators: Vec<Operator>,
    /// Set when the registry is the development operator alone.
    pub development: bool,
}

/// Console tokens start with this, so that a token pasted in the wrong place is recognisable.
pub const TOKEN_PREFIX: &str = "gkc_";

impl Registry {
    /// Parse an operator file's text. Every name must be `<team>:<who>`, unique; every hash 64 hex
    /// digits; an operator that can do anything at all must at least `read`.
    pub fn parse(text: &str) -> Result<Registry, String> {
        let file: OperatorFile = toml::from_str(text).map_err(|e| format!("operator file: {}", e.message()))?;
        let mut operators: Vec<Operator> = Vec::new();
        for e in file.operator {
            crate::ids::operator(&e.name).map_err(|err| format!("operator file: {}", err.detail))?;
            if operators.iter().any(|o| o.name == e.name) {
                return Err(format!("operator file: {} is listed twice", e.name));
            }
            let hash = e.token_sha256.trim().to_ascii_lowercase();
            if hash.len() != 64 || !hash.chars().all(|c| c.is_ascii_hexdigit()) {
                return Err(format!("operator file: {}: token_sha256 is not 64 hex digits", e.name));
            }
            if operators.iter().any(|o| o.token_sha256 == hash) {
                return Err(format!("operator file: {} shares a token with another operator", e.name));
            }
            if !e.can.is_empty() && !e.can.contains(&Can::Read) {
                return Err(format!("operator file: {}: every operator can \"read\"", e.name));
            }
            for ns in &e.settings {
                let ok = ns == "*" || (!ns.is_empty() && ns.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_'));
                if !ok {
                    return Err(format!("operator file: {}: settings namespace {:?} is not a word or *", e.name, ns));
                }
            }
            if !e.settings.is_empty() && !e.can.contains(&Can::Settings) {
                return Err(format!("operator file: {}: settings namespaces without \"settings\" in can", e.name));
            }
            if e.disabled {
                continue;
            }
            let mut can = e.can.clone();
            can.sort();
            can.dedup();
            operators.push(Operator { name: e.name, can, settings: e.settings, token_sha256: hash });
        }
        Ok(Registry { operators, development: false })
    }

    pub fn load(path: &Path) -> Result<Registry, String> {
        let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {}", path.display(), e))?;
        Registry::parse(&text)
    }

    /// The development operator: `dev:<user>`, every capability, every namespace, holding `token`.
    pub fn development(user: &str, token: &str) -> Registry {
        let who: String = user
            .chars()
            .map(|c| c.to_ascii_lowercase())
            .filter(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '.' | '_'))
            .collect();
        let who = if who.is_empty() { "developer".to_string() } else { who };
        Registry {
            operators: vec![Operator {
                name: format!("dev:{}", who),
                can: Can::ALL.to_vec(),
                settings: vec!["*".to_string()],
                token_sha256: random::sha256_hex(token),
            }],
            development: true,
        }
    }

    /// Read the development token from `path`, or make one and write it there (mode 0600).
    pub fn development_token(path: &Path) -> Result<String, String> {
        if let Ok(text) = std::fs::read_to_string(path) {
            let t = text.trim().to_string();
            if t.starts_with(TOKEN_PREFIX) && t.len() > TOKEN_PREFIX.len() + 20 {
                return Ok(t);
            }
        }
        let token = format!("{}{}", TOKEN_PREFIX, random::url_safe(24).map_err(|e| e.to_string())?);
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir).map_err(|e| format!("{}: {}", dir.display(), e))?;
        }
        write_private(path, &format!("{}\n", token))?;
        Ok(token)
    }

    /// The operator holding `token`, if any.
    pub fn authenticate(&self, token: &str) -> Option<&Operator> {
        let token = token.trim();
        if !token.starts_with(TOKEN_PREFIX) {
            return None;
        }
        let hash = random::sha256_hex(token);
        // Compare against every entry, so the time taken does not say which one matched.
        let mut found = None;
        for o in &self.operators {
            if random::constant_time_eq(&o.token_sha256, &hash) && found.is_none() {
                found = Some(o);
            }
        }
        found
    }

    pub fn by_name(&self, name: &str) -> Option<&Operator> {
        self.operators.iter().find(|o| o.name == name)
    }

    pub fn len(&self) -> usize {
        self.operators.len()
    }

    pub fn is_empty(&self) -> bool {
        self.operators.is_empty()
    }

    pub fn names(&self) -> Vec<&str> {
        self.operators.iter().map(|o| o.name.as_str()).collect()
    }
}

#[cfg(unix)]
fn write_private(path: &Path, text: &str) -> Result<(), String> {
    use std::io::Write;
    use std::os::unix::fs::OpenOptionsExt;
    let mut f = std::fs::OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(true)
        .mode(0o600)
        .open(path)
        .map_err(|e| format!("{}: {}", path.display(), e))?;
    f.write_all(text.as_bytes()).map_err(|e| format!("{}: {}", path.display(), e))
}

#[cfg(not(unix))]
fn write_private(path: &Path, text: &str) -> Result<(), String> {
    std::fs::write(path, text).map_err(|e| format!("{}: {}", path.display(), e))
}

#[cfg(test)]
mod tests {
    use super::*;

    const ALICE: &str = "gkc_alice-token-for-tests-only-000000";
    const BILL: &str = "gkc_billing-job-token-for-tests-00000";

    fn file() -> String {
        format!(
            r#"
[[operator]]
name = "am:alice"
token_sha256 = "{}"
can = ["read", "tenants", "settings"]
settings = ["account", "billing"]

[[operator]]
name = "billing:invoicing-job"
token_sha256 = "{}"
can = ["read", "settings"]
settings = ["billing"]

[[operator]]
name = "support:gone"
token_sha256 = "{}"
can = ["read"]
disabled = true
"#,
            random::sha256_hex(ALICE),
            random::sha256_hex(BILL),
            random::sha256_hex("gkc_someone-who-left-the-company-0000"),
        )
    }

    #[test]
    fn authenticates_by_token_hash() {
        let r = Registry::parse(&file()).unwrap();
        assert_eq!(r.len(), 2, "disabled operators are left out");
        assert_eq!(r.authenticate(ALICE).unwrap().name, "am:alice");
        assert_eq!(r.authenticate(&format!(" {}\n", BILL)).unwrap().name, "billing:invoicing-job");
        assert!(r.authenticate("gkc_someone-who-left-the-company-0000").is_none());
        assert!(r.authenticate("gkc_wrong").is_none());
        assert!(r.authenticate(&random::sha256_hex(ALICE)).is_none(), "the hash is not the token");
    }

    #[test]
    fn capabilities_and_namespaces() {
        let r = Registry::parse(&file()).unwrap();
        let alice = r.authenticate(ALICE).unwrap();
        assert_eq!(alice.team(), "am");
        assert!(alice.may(Can::Tenants));
        assert!(!alice.may(Can::Revoke));
        assert_eq!(alice.require(Can::Revoke).unwrap_err().code, "forbidden");
        assert!(alice.may_write_setting("billing.invoice_day"));
        assert!(alice.may_write_setting("account.owner"));
        assert!(!alice.may_write_setting("sso.provider"));
        assert_eq!(alice.require_setting("sso.provider").unwrap_err().code, "namespace_forbidden");
        let job = r.authenticate(BILL).unwrap();
        assert!(job.may_write_setting("billing.po_number"));
        assert!(!job.may_write_setting("account.owner"));
    }

    #[test]
    fn refuses_malformed_files() {
        let h = random::sha256_hex("gkc_x");
        let cases = [
            format!("[[operator]]\nname = \"alice\"\ntoken_sha256 = \"{}\"\ncan = [\"read\"]\n", h),
            "[[operator]]\nname = \"am:a\"\ntoken_sha256 = \"abc\"\ncan = [\"read\"]\n".to_string(),
            format!("[[operator]]\nname = \"am:a\"\ntoken_sha256 = \"{}\"\ncan = [\"tenants\"]\n", h),
            format!("[[operator]]\nname = \"am:a\"\ntoken_sha256 = \"{}\"\ncan = [\"read\"]\nsettings = [\"billing\"]\n", h),
            format!("[[operator]]\nname = \"am:a\"\ntoken_sha256 = \"{}\"\ncan = [\"read\", \"fly\"]\n", h),
            format!("[[operator]]\nname = \"am:a\"\ntoken_sha256 = \"{h}\"\ncan = [\"read\"]\n[[operator]]\nname = \"am:a\"\ntoken_sha256 = \"{h}\"\ncan = [\"read\"]\n"),
            format!("[[operator]]\nname = \"am:a\"\ntoken_sha256 = \"{}\"\ncan = [\"read\", \"settings\"]\nsettings = [\"Bill.ing\"]\n", h),
            format!("[[operator]]\nname = \"am:a\"\ntoken_sha256 = \"{}\"\nrole = \"admin\"\n", h),
        ];
        for text in &cases {
            assert!(Registry::parse(text).is_err(), "accepted:\n{}", text);
        }
    }

    #[test]
    fn the_development_operator_can_do_everything() {
        let r = Registry::development("Pat Lee", "gkc_dev-token-0000000000000000000");
        let op = r.authenticate("gkc_dev-token-0000000000000000000").unwrap();
        assert_eq!(op.name, "dev:patlee");
        assert!(Can::ALL.iter().all(|c| op.may(*c)));
        assert!(op.may_write_setting("anything.at_all"));
        assert!(r.development);
        assert_eq!(Registry::development("", "gkc_x").names(), vec!["dev:developer"]);
    }

    #[test]
    fn the_development_token_is_kept_between_starts() {
        let dir = std::env::temp_dir().join(format!("gk-console-devtoken-{}", std::process::id()));
        let path = dir.join(".gatekeep").join("console-token");
        let first = Registry::development_token(&path).unwrap();
        assert!(first.starts_with(TOKEN_PREFIX));
        assert_eq!(Registry::development_token(&path).unwrap(), first);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            assert_eq!(std::fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
        }
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
