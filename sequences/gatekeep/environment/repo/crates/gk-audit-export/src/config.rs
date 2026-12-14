//! The export's settings, from the environment (runbook audit-export.md):
//!
//! | Variable | Default | What |
//! |---|---|---|
//! | `GK_AUDIT_EXPORT_DESTINATIONS` | unset | the destinations file (destinations.rs) |
//! | `GK_AUDIT_EXPORT_SINK_DIR` | unset | a workstation: every tenant to a file in this directory instead |
//! | `GK_AUDIT_EXPORT_STATE` | `.gatekeep/audit-export` | cursors and `status.json` |
//! | `GK_AUDIT_EXPORT_INTERVAL_MS` | `2000` | pause between passes when caught up |
//! | `GK_AUDIT_EXPORT_BATCH` | `500` | entries per delivery (1-5000) |
//! | `GK_AUDIT_EXPORT_GAP_GRACE_MS` | `30000` | how long a missing id holds the watermark (watermark.rs) |
//! | `GK_AUDIT_EXPORT_TIMEOUT_MS` | `10000` | per HTTP delivery |
//! | `GK_AUDIT_EXPORT_MAX_BACKOFF_S` | `300` | the longest wait after failures |
//! | `PG*` | libpq's | the database (as the gateway reads them) |
//!
//! Exactly one of `GK_AUDIT_EXPORT_DESTINATIONS` and `GK_AUDIT_EXPORT_SINK_DIR` is set (or the
//! `--destinations` / `--sink-dir` options).
use std::path::PathBuf;
use std::time::Duration;

#[derive(Debug, Clone, PartialEq)]
pub struct Config {
    pub destinations: Option<PathBuf>,
    pub sink_dir: Option<PathBuf>,
    pub state: PathBuf,
    pub interval: Duration,
    pub batch: i64,
    pub grace: Duration,
    pub timeout: Duration,
    pub max_backoff: Duration,
}

pub const DEFAULT_STATE: &str = ".gatekeep/audit-export";

fn number(var: &impl Fn(&str) -> Option<String>, name: &str, default: u64, range: std::ops::RangeInclusive<u64>) -> Result<u64, String> {
    match var(name) {
        None => Ok(default),
        Some(v) => v
            .trim()
            .parse::<u64>()
            .ok()
            .filter(|n| range.contains(n))
            .ok_or_else(|| format!("{}: {} is not a number from {} to {}", name, v, range.start(), range.end())),
    }
}

impl Config {
    pub fn from_env() -> Result<Config, String> {
        Config::from_vars(|k| std::env::var(k).ok().filter(|v| !v.is_empty()))
    }

    pub fn from_vars(var: impl Fn(&str) -> Option<String>) -> Result<Config, String> {
        Ok(Config {
            destinations: var("GK_AUDIT_EXPORT_DESTINATIONS").map(PathBuf::from),
            sink_dir: var("GK_AUDIT_EXPORT_SINK_DIR").map(PathBuf::from),
            state: PathBuf::from(var("GK_AUDIT_EXPORT_STATE").unwrap_or_else(|| DEFAULT_STATE.to_string())),
            interval: Duration::from_millis(number(&var, "GK_AUDIT_EXPORT_INTERVAL_MS", 2000, 100..=600_000)?),
            batch: number(&var, "GK_AUDIT_EXPORT_BATCH", 500, 1..=5000)? as i64,
            grace: Duration::from_millis(number(&var, "GK_AUDIT_EXPORT_GAP_GRACE_MS", 30_000, 0..=3_600_000)?),
            timeout: Duration::from_millis(number(&var, "GK_AUDIT_EXPORT_TIMEOUT_MS", 10_000, 100..=120_000)?),
            max_backoff: Duration::from_secs(number(&var, "GK_AUDIT_EXPORT_MAX_BACKOFF_S", 300, 1..=3600)?),
        })
    }

    /// The one source of destinations, or why there is none.
    pub fn check_destinations(&self) -> Result<(), String> {
        match (&self.destinations, &self.sink_dir) {
            (Some(_), Some(_)) => Err("GK_AUDIT_EXPORT_DESTINATIONS and GK_AUDIT_EXPORT_SINK_DIR are both set; a workstation uses one".into()),
            (None, None) => Err("no destinations: set GK_AUDIT_EXPORT_DESTINATIONS (or GK_AUDIT_EXPORT_SINK_DIR on a workstation)".into()),
            _ => Ok(()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn from(pairs: &[(&str, &str)]) -> Result<Config, String> {
        let m: HashMap<String, String> = pairs.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect();
        Config::from_vars(|k| m.get(k).cloned())
    }

    #[test]
    fn defaults() {
        let c = from(&[]).unwrap();
        assert_eq!(c.state, PathBuf::from(DEFAULT_STATE));
        assert_eq!(c.batch, 500);
        assert_eq!(c.grace, Duration::from_secs(30));
        assert!(c.check_destinations().unwrap_err().contains("no destinations"));
    }

    #[test]
    fn one_source_of_destinations() {
        let c = from(&[("GK_AUDIT_EXPORT_DESTINATIONS", "/etc/d.toml"), ("GK_AUDIT_EXPORT_SINK_DIR", "/tmp/s")]).unwrap();
        assert!(c.check_destinations().unwrap_err().contains("both"));
        assert!(from(&[("GK_AUDIT_EXPORT_SINK_DIR", "/tmp/s")]).unwrap().check_destinations().is_ok());
    }
}
