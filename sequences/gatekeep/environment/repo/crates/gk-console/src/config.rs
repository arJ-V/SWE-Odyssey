//! The console's settings, from the environment (docs/console/README.md, "Running it"):
//!
//! | Variable | Default | What |
//! |---|---|---|
//! | `GK_CONSOLE_ADDR` | `127.0.0.1:9902` | where the console listens |
//! | `GK_CONSOLE_OPERATORS` | unset | the operator file (operators.rs); unset: one development operator |
//! | `GK_CONSOLE_READ_ONLY` | `0` | `1` refuses every write (a console pointed at a rehearsal copy) |
//! | `GK_CONSOLE_POOL` | `4` | database connections |
//! | `GK_CONSOLE_GATEWAY_ADMIN` | `http://127.0.0.1:9901` | the gateway's admin listener |
//! | `GK_CONSOLE_GATEWAY_TIMEOUT_MS` | `1500` | how long the console waits for it |
//! | `GK_CONSOLE_SESSION_TTL_S` | `28800` | how long a browser session lasts |
//! | `GK_REPO` | the directory above the working directory that holds `policies/` | the repository whose bundle files `policies` compares with |
//! | `PG*` | libpq's | the database (as the gateway reads them, `gk_core::db::pg_config`) |
//!
//! `GK_ADMIN_TOKEN`, when set, is the gateway's admin token; otherwise the console reads
//! `.gatekeep/admin-token` in the repository at each call, which `gatectl up` writes.
use std::net::SocketAddr;
use std::path::{Path, PathBuf};
use std::time::Duration;

#[derive(Debug, Clone)]
pub struct Config {
    pub addr: SocketAddr,
    pub operators: Option<PathBuf>,
    pub read_only: bool,
    pub pool_size: usize,
    pub gateway_admin: String,
    pub gateway_timeout: Duration,
    pub admin_token: Option<String>,
    pub session_ttl_s: i64,
    pub repo: Option<PathBuf>,
    /// The database name, for the page header and the read-only refusal.
    pub database: String,
}

pub const DEFAULT_ADDR: &str = "127.0.0.1:9902";
pub const DEFAULT_GATEWAY_ADMIN: &str = "http://127.0.0.1:9901";

fn truthy(v: &str) -> bool {
    matches!(v.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes" | "on")
}

impl Config {
    /// From the process environment.
    pub fn from_env() -> Result<Config, String> {
        let cwd = std::env::current_dir().ok();
        Config::from_vars(|k| std::env::var(k).ok().filter(|v| !v.is_empty()), cwd.as_deref())
    }

    /// From any variable lookup (tests pass a map). `cwd` is where the repository is looked for
    /// when `GK_REPO` is not set.
    pub fn from_vars(var: impl Fn(&str) -> Option<String>, cwd: Option<&Path>) -> Result<Config, String> {
        let addr_text = var("GK_CONSOLE_ADDR").unwrap_or_else(|| DEFAULT_ADDR.to_string());
        let addr: SocketAddr = addr_text.parse().map_err(|_| format!("GK_CONSOLE_ADDR: {} is not host:port", addr_text))?;
        let pool_size = match var("GK_CONSOLE_POOL") {
            Some(v) => v.parse::<usize>().ok().filter(|n| (1..=64).contains(n)).ok_or_else(|| format!("GK_CONSOLE_POOL: {} is not 1-64", v))?,
            None => 4,
        };
        let gateway_admin = var("GK_CONSOLE_GATEWAY_ADMIN").unwrap_or_else(|| DEFAULT_GATEWAY_ADMIN.to_string());
        if !gateway_admin.starts_with("http://") {
            return Err(format!("GK_CONSOLE_GATEWAY_ADMIN: {} is not an http:// URL", gateway_admin));
        }
        let timeout_ms = match var("GK_CONSOLE_GATEWAY_TIMEOUT_MS") {
            Some(v) => v.parse::<u64>().map_err(|_| format!("GK_CONSOLE_GATEWAY_TIMEOUT_MS: {} is not a number", v))?,
            None => 1500,
        };
        let session_ttl_s = match var("GK_CONSOLE_SESSION_TTL_S") {
            Some(v) => v.parse::<i64>().ok().filter(|n| *n >= 60).ok_or_else(|| format!("GK_CONSOLE_SESSION_TTL_S: {} is not at least 60", v))?,
            None => 8 * 3600,
        };
        let repo = match var("GK_REPO") {
            Some(p) => Some(PathBuf::from(p)),
            None => cwd.and_then(find_repo),
        };
        Ok(Config {
            addr,
            operators: var("GK_CONSOLE_OPERATORS").map(PathBuf::from),
            read_only: var("GK_CONSOLE_READ_ONLY").map(|v| truthy(&v)).unwrap_or(false),
            pool_size,
            gateway_admin: gateway_admin.trim_end_matches('/').to_string(),
            gateway_timeout: Duration::from_millis(timeout_ms),
            admin_token: var("GK_ADMIN_TOKEN"),
            session_ttl_s,
            repo,
            database: var("PGDATABASE").unwrap_or_else(|| "gatekeep".to_string()),
        })
    }

    /// Where the gateway's admin token is: the variable's value, or the file `gatectl up` writes.
    pub fn admin_token_file(&self) -> crate::gateway::AdminToken {
        match (&self.admin_token, &self.repo) {
            (Some(t), _) => crate::gateway::AdminToken::Fixed(t.clone()),
            (None, Some(repo)) => crate::gateway::AdminToken::File(repo.join(".gatekeep").join("admin-token")),
            (None, None) => crate::gateway::AdminToken::None,
        }
    }

    /// The development operator's token file (operators.rs), in the repository's `.gatekeep/`.
    pub fn dev_token_file(&self) -> Option<PathBuf> {
        self.repo.as_ref().map(|r| r.join(".gatekeep").join("console-token"))
    }
}

/// The repository root: `dir` or the nearest directory above it with `policies/` and `gateway/`.
pub fn find_repo(dir: &Path) -> Option<PathBuf> {
    let mut at = Some(dir);
    while let Some(d) = at {
        if d.join("policies").is_dir() && d.join("gateway").is_dir() {
            return Some(d.to_path_buf());
        }
        at = d.parent();
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn vars(pairs: &[(&str, &str)]) -> impl Fn(&str) -> Option<String> {
        let map: HashMap<String, String> = pairs.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect();
        move |k| map.get(k).cloned()
    }

    #[test]
    fn defaults() {
        let c = Config::from_vars(vars(&[]), None).unwrap();
        assert_eq!(c.addr.to_string(), DEFAULT_ADDR);
        assert_eq!(c.pool_size, 4);
        assert!(!c.read_only);
        assert_eq!(c.gateway_admin, DEFAULT_GATEWAY_ADMIN);
        assert_eq!(c.gateway_timeout, Duration::from_millis(1500));
        assert_eq!(c.database, "gatekeep");
        assert!(c.repo.is_none());
        assert!(matches!(c.admin_token_file(), crate::gateway::AdminToken::None));
    }

    #[test]
    fn overrides() {
        let c = Config::from_vars(
            vars(&[
                ("GK_CONSOLE_ADDR", "127.0.0.1:19902"),
                ("GK_CONSOLE_READ_ONLY", "yes"),
                ("GK_CONSOLE_POOL", "2"),
                ("GK_CONSOLE_GATEWAY_ADMIN", "http://127.0.0.1:10001/"),
                ("GK_ADMIN_TOKEN", "abc"),
                ("GK_REPO", "/srv/gatekeep"),
                ("PGDATABASE", "gatekeep_rehearse"),
            ]),
            None,
        )
        .unwrap();
        assert_eq!(c.addr.port(), 19902);
        assert!(c.read_only);
        assert_eq!(c.pool_size, 2);
        assert_eq!(c.gateway_admin, "http://127.0.0.1:10001");
        assert!(matches!(c.admin_token_file(), crate::gateway::AdminToken::Fixed(ref t) if t == "abc"));
        assert_eq!(c.dev_token_file().unwrap(), PathBuf::from("/srv/gatekeep/.gatekeep/console-token"));
        assert_eq!(c.database, "gatekeep_rehearse");
    }

    #[test]
    fn refuses_bad_values() {
        assert!(Config::from_vars(vars(&[("GK_CONSOLE_ADDR", "9902")]), None).is_err());
        assert!(Config::from_vars(vars(&[("GK_CONSOLE_POOL", "0")]), None).is_err());
        assert!(Config::from_vars(vars(&[("GK_CONSOLE_POOL", "many")]), None).is_err());
        assert!(Config::from_vars(vars(&[("GK_CONSOLE_GATEWAY_ADMIN", "https://gw")]), None).is_err());
        assert!(Config::from_vars(vars(&[("GK_CONSOLE_SESSION_TTL_S", "5")]), None).is_err());
    }

    #[test]
    fn finds_the_repository_above_the_working_directory() {
        let root = std::env::temp_dir().join(format!("gk-console-find-repo-{}", std::process::id()));
        let deep = root.join("crates").join("gk-console").join("src");
        std::fs::create_dir_all(&deep).unwrap();
        std::fs::create_dir_all(root.join("policies")).unwrap();
        std::fs::create_dir_all(root.join("gateway")).unwrap();
        assert_eq!(find_repo(&deep).unwrap(), root);
        let c = Config::from_vars(vars(&[]), Some(&deep)).unwrap();
        assert_eq!(c.repo.as_deref(), Some(root.as_path()));
        std::fs::remove_dir_all(&root).unwrap();
    }
}
