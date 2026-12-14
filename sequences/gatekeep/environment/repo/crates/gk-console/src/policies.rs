//! Policy status and show (ADR 0003, ADR 0011): which version of each bundle is in force, where it
//! came from, and how that compares with the repository and with the running gateway.
//!
//! Three places can disagree, and each disagreement means something different:
//!
//! | Field | Compares | When it is true |
//! |---|---|---|
//! | `in_repository` | the active version with `policies/<layer>/<name>.v<N>.toml` | false for a version pushed from the console and not yet pulled into the repository (`gatectl policy pull`) |
//! | `repository_ahead` | the newest file with the active version | the repository has a later version that has not been deployed |
//! | `sha_matches` | the deployed source's sha256 with the file's | false when the file was edited after it was deployed (the lock forbids it; `gatectl verify` says so) |
//! | `live_version` | the active version with the gateway's `GET /admin/snapshot` | differs while the gateway has not rebuilt, or when it kept the previous version in force |
//!
//! The console only reads here: pushing and pulling bundles is `gatectl policy push` and `pull`,
//! which the runbooks govern; a release owns the repository's bundles.
use crate::error::ConsoleError;
use crate::gateway::LiveSnapshot;
use crate::model::BundleVersionRow;
use crate::repo::{self, BundleFile};
use serde::Serialize;
use std::collections::BTreeMap;
use std::path::Path;
use tokio_postgres::Client;

fn version_row(r: &tokio_postgres::Row) -> BundleVersionRow {
    BundleVersionRow {
        layer: r.get(0),
        name: r.get(1),
        version: r.get(2),
        sha256: r.get(3),
        active: r.get(4),
        origin: r.get(5),
        activated_at: r.get(6),
        activated_by: r.get(7),
    }
}

const COLUMNS: &str = "layer, name, version, sha256, active, origin, activated_at, activated_by";
const ORDER: &str = "array_position(ARRAY['platform','tenant','route'], layer), name, version";

pub async fn versions(c: &Client) -> Result<Vec<BundleVersionRow>, ConsoleError> {
    let rows = c.query(&format!("SELECT {} FROM gk.policy_bundles ORDER BY {}", COLUMNS, ORDER), &[]).await?;
    Ok(rows.iter().map(version_row).collect())
}

/// One bundle's line in the status.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct BundleStatus {
    pub bundle: String,
    pub layer: String,
    pub name: String,
    /// Every deployed or pushed version, ascending.
    pub versions: Vec<i32>,
    pub active: Option<ActiveVersion>,
    /// The newest version file in the repository, if any.
    pub repository_latest: Option<i32>,
    pub repository_ahead: bool,
    /// What the running gateway has compiled for this bundle; `None` when the gateway did not
    /// answer or does not report the bundle.
    pub live_version: Option<i64>,
    /// As the gateway reports it (gateways from before that field leave it out).
    pub live_enforced: Option<bool>,
    /// Short phrases for the operator: what to look at.
    pub attention: Vec<String>,
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct ActiveVersion {
    pub version: i32,
    pub origin: String,
    pub activated_at: Option<i64>,
    pub activated_by: String,
    pub in_repository: bool,
    pub in_lock: bool,
    /// The repository file's sha256 equals the deployed source's; `None` without a file.
    pub sha_matches: Option<bool>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Status {
    pub bundles: Vec<BundleStatus>,
    /// The gateway's snapshot generation, when it answered.
    pub generation: Option<i64>,
    /// Why the gateway's view is missing, when it is.
    pub gateway_error: Option<String>,
    /// Why the repository's view is missing, when it is (no repository configured).
    pub repository_error: Option<String>,
}

/// Put the three views together. Pure: the caller reads the rows, the files and the snapshot.
pub fn status(
    rows: &[BundleVersionRow],
    files: Option<&[BundleFile]>,
    lock: Option<&BTreeMap<String, String>>,
    live: Option<&LiveSnapshot>,
) -> Vec<BundleStatus> {
    let mut by_bundle: BTreeMap<(usize, String, String), Vec<&BundleVersionRow>> = BTreeMap::new();
    let order = |l: &str| crate::ids::LAYERS.iter().position(|x| *x == l).unwrap_or(9);
    for r in rows {
        by_bundle.entry((order(&r.layer), r.layer.clone(), r.name.clone())).or_default().push(r);
    }
    // Bundles that only the repository has (never deployed) are listed too.
    if let Some(files) = files {
        for f in files {
            by_bundle.entry((order(&f.layer), f.layer.clone(), f.name.clone())).or_default();
        }
    }
    let mut out = Vec::new();
    for ((_, layer, name), versions) in by_bundle {
        let file_of = |v: i32| files.and_then(|fs| fs.iter().find(|f| f.layer == layer && f.name == name && f.version == v));
        let repository_latest = files.and_then(|fs| fs.iter().filter(|f| f.layer == layer && f.name == name).map(|f| f.version).max());
        let active = versions.iter().find(|r| r.active).map(|r| {
            let file = file_of(r.version);
            ActiveVersion {
                version: r.version,
                origin: r.origin.clone(),
                activated_at: r.activated_at,
                activated_by: r.activated_by.clone(),
                in_repository: file.is_some(),
                in_lock: lock.map(|l| l.contains_key(&repo::lock_key(&layer, &name, r.version))).unwrap_or(false),
                sha_matches: file.map(|f| f.sha256 == r.sha256),
            }
        });
        let live_b = live.and_then(|s| s.bundle(&layer, &name));
        let mut attention = Vec::new();
        let repository_ahead = match (&active, repository_latest) {
            (Some(a), Some(latest)) => latest > a.version,
            (None, Some(_)) => true,
            _ => false,
        };
        if let Some(a) = &active {
            if files.is_some() && !a.in_repository {
                attention.push(format!("active v{} ({}) is not in this repository", a.version, a.origin));
            }
            if a.sha_matches == Some(false) {
                attention.push(format!("v{}'s file differs from what was deployed", a.version));
            }
            if let Some(lb) = live_b {
                if lb.version != a.version as i64 {
                    attention.push(format!("the gateway runs v{}, the database's active version is v{}", lb.version, a.version));
                }
                if lb.enforced == Some(false) {
                    attention.push(format!("the gateway does not enforce v{}", lb.version));
                }
            } else if live.is_some() {
                attention.push("the gateway reports no version of this bundle".to_string());
            }
        } else if !versions.is_empty() {
            attention.push("no version is active".to_string());
        }
        if repository_ahead {
            if let Some(latest) = repository_latest {
                attention.push(format!("the repository has v{}, not deployed", latest));
            }
        }
        out.push(BundleStatus {
            bundle: format!("{}/{}", layer, name),
            layer: layer.clone(),
            name: name.clone(),
            versions: versions.iter().map(|r| r.version).collect(),
            active,
            repository_latest,
            repository_ahead,
            live_version: live_b.map(|b| b.version),
            live_enforced: live_b.and_then(|b| b.enforced),
            attention,
        });
    }
    out
}

/// The whole status: rows from the database, files from `repo` (when known), the gateway's
/// snapshot (when it answers).
pub async fn full_status(c: &Client, repo_dir: Option<&Path>, gateway: &crate::gateway::Gateway) -> Result<Status, ConsoleError> {
    let rows = versions(c).await?;
    let (files, lock, repository_error) = match repo_dir {
        Some(dir) => match repo::lock(dir) {
            Ok(l) => (Some(repo::bundle_files(dir)), Some(l), None),
            Err(e) => (Some(repo::bundle_files(dir)), None, Some(e)),
        },
        None => (None, None, Some("no repository (set GK_REPO, or start the console inside the repository)".to_string())),
    };
    let (live, gateway_error) = match gateway.snapshot().await {
        Ok(s) => (Some(s), None),
        Err(e) => (None, Some(e)),
    };
    Ok(Status {
        bundles: status(&rows, files.as_deref(), lock.as_ref(), live.as_ref()),
        generation: live.as_ref().map(|s| s.generation),
        gateway_error,
        repository_error,
    })
}

/// One version's source, as deployed (or pushed).
#[derive(Debug, Clone, Serialize)]
pub struct Shown {
    #[serde(flatten)]
    pub row: BundleVersionRow,
    pub source: String,
}

/// The source of `<layer>/<name>` at `version`, or of its active version.
pub async fn show(c: &Client, layer: &str, name: &str, version: Option<i32>) -> Result<Shown, ConsoleError> {
    crate::ids::layer(layer)?;
    crate::ids::bundle_name(name)?;
    let row = match version {
        Some(v) => {
            c.query_opt(
                &format!("SELECT {}, source FROM gk.policy_bundles WHERE layer = $1 AND name = $2 AND version = $3", COLUMNS),
                &[&layer, &name, &v],
            )
            .await?
        }
        None => {
            c.query_opt(&format!("SELECT {}, source FROM gk.policy_bundles WHERE layer = $1 AND name = $2 AND active", COLUMNS), &[&layer, &name])
                .await?
        }
    };
    let r = row.ok_or_else(|| {
        ConsoleError::not_found(match version {
            Some(v) => format!("{}/{} v{} was never deployed", layer, name, v),
            None => format!("{}/{} has no active version", layer, name),
        })
    })?;
    Ok(Shown { row: version_row(&r), source: r.get(8) })
}

/// Every version of one bundle, ascending, without sources.
pub async fn history(c: &Client, layer: &str, name: &str) -> Result<Vec<BundleVersionRow>, ConsoleError> {
    crate::ids::layer(layer)?;
    crate::ids::bundle_name(name)?;
    let rows = c
        .query(&format!("SELECT {} FROM gk.policy_bundles WHERE layer = $1 AND name = $2 ORDER BY version", COLUMNS), &[&layer, &name])
        .await?;
    if rows.is_empty() {
        return Err(ConsoleError::not_found(format!("bundle {}/{} was never deployed", layer, name)));
    }
    Ok(rows.iter().map(version_row).collect())
}

/// `<layer>/<name>[@<version>]` (as `gatectl policy show` takes it) to its parts.
pub fn parse_bundle_arg(arg: &str) -> Result<(String, String, Option<i32>), ConsoleError> {
    let (bundle, version) = match arg.split_once('@') {
        Some((b, v)) => {
            let n = v.trim_start_matches('v').parse::<i32>().map_err(|_| ConsoleError::bad_request(format!("{}: the version after @ is a number", arg)))?;
            (b, Some(n))
        }
        None => (arg, None),
    };
    let (layer, name) = bundle.split_once('/').ok_or_else(|| ConsoleError::bad_request(format!("{}: name a bundle as <layer>/<name>[@<version>]", arg)))?;
    crate::ids::layer(layer)?;
    crate::ids::bundle_name(name)?;
    Ok((layer.to_string(), name.to_string(), version))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::gateway::LiveBundle;
    use std::path::PathBuf;

    fn row(layer: &str, name: &str, version: i32, active: bool, origin: &str, sha: &str) -> BundleVersionRow {
        BundleVersionRow {
            layer: layer.into(),
            name: name.into(),
            version,
            sha256: sha.into(),
            active,
            origin: origin.into(),
            activated_at: Some(1_700_000_000),
            activated_by: "deploy".into(),
        }
    }

    fn file(layer: &str, name: &str, version: i32, sha: &str) -> BundleFile {
        BundleFile { layer: layer.into(), name: name.into(), version, path: PathBuf::from(format!("policies/{}/{}.v{}.toml", layer, name, version)), sha256: sha.into() }
    }

    fn live(bundles: &[(&str, &str, i64, Option<bool>)]) -> LiveSnapshot {
        LiveSnapshot {
            generation: 3,
            routes: None,
            bundles: bundles.iter().map(|(l, n, v, e)| LiveBundle { layer: l.to_string(), name: n.to_string(), version: *v, enforced: *e }).collect(),
            limiters: vec![],
        }
    }

    #[test]
    fn in_step() {
        let rows = vec![row("route", "orders", 1, true, "deploy", "aa")];
        let files = vec![file("route", "orders", 1, "aa")];
        let lock = BTreeMap::from([("route/orders.v1".to_string(), "aa".to_string())]);
        let s = status(&rows, Some(&files), Some(&lock), Some(&live(&[("route", "orders", 1, None)])));
        assert_eq!(s.len(), 1);
        let b = &s[0];
        assert_eq!(b.bundle, "route/orders");
        let a = b.active.as_ref().unwrap();
        assert!(a.in_repository && a.in_lock);
        assert_eq!(a.sha_matches, Some(true));
        assert_eq!(b.live_version, Some(1));
        assert!(b.attention.is_empty(), "{:?}", b.attention);
    }

    #[test]
    fn a_pushed_version_not_in_the_repository() {
        let rows = vec![row("platform", "hotfix", 1, true, "push", "cc")];
        let s = status(&rows, Some(&[]), Some(&BTreeMap::new()), None);
        let b = &s[0];
        let a = b.active.as_ref().unwrap();
        assert_eq!(a.origin, "push");
        assert!(!a.in_repository);
        assert_eq!(a.sha_matches, None);
        assert_eq!(b.attention, vec!["active v1 (push) is not in this repository".to_string()]);
    }

    #[test]
    fn the_repository_ahead_and_the_gateway_behind() {
        let rows = vec![row("tenant", "isolation", 3, false, "deploy", "a3"), row("tenant", "isolation", 4, true, "deploy", "a4")];
        let files = vec![file("tenant", "isolation", 3, "a3"), file("tenant", "isolation", 4, "a4"), file("tenant", "isolation", 5, "a5")];
        let s = status(&rows, Some(&files), None, Some(&live(&[("tenant", "isolation", 3, Some(true))])));
        let b = &s[0];
        assert_eq!(b.versions, vec![3, 4]);
        assert_eq!(b.repository_latest, Some(5));
        assert!(b.repository_ahead);
        assert!(b.attention.iter().any(|a| a.contains("gateway runs v3")), "{:?}", b.attention);
        assert!(b.attention.iter().any(|a| a.contains("has v5, not deployed")), "{:?}", b.attention);
    }

    #[test]
    fn an_edited_file_and_an_unenforced_version() {
        let rows = vec![row("route", "files", 1, true, "deploy", "orig")];
        let files = vec![file("route", "files", 1, "edited")];
        let s = status(&rows, Some(&files), None, Some(&live(&[("route", "files", 1, Some(false))])));
        let b = &s[0];
        assert_eq!(b.active.as_ref().unwrap().sha_matches, Some(false));
        assert_eq!(b.live_enforced, Some(false));
        assert!(b.attention.iter().any(|a| a.contains("differs from what was deployed")));
        assert!(b.attention.iter().any(|a| a.contains("does not enforce v1")));
    }

    #[test]
    fn files_never_deployed_are_listed() {
        let s = status(&[], Some(&[file("route", "reports", 1, "r1")]), None, None);
        assert_eq!(s.len(), 1);
        assert!(s[0].active.is_none());
        assert!(s[0].repository_ahead);
        assert!(s[0].versions.is_empty());
    }

    #[test]
    fn without_a_repository_nothing_is_claimed_about_it() {
        let rows = vec![row("route", "orders", 1, true, "deploy", "aa")];
        let s = status(&rows, None, None, None);
        let a = s[0].active.as_ref().unwrap();
        assert!(!a.in_repository);
        assert!(s[0].attention.is_empty(), "{:?}", s[0].attention);
    }

    #[test]
    fn layers_order_platform_tenant_route() {
        let rows = vec![row("route", "a", 1, true, "deploy", "x"), row("platform", "z", 1, true, "deploy", "y"), row("tenant", "m", 1, true, "deploy", "z")];
        let s = status(&rows, None, None, None);
        let names: Vec<&str> = s.iter().map(|b| b.bundle.as_str()).collect();
        assert_eq!(names, vec!["platform/z", "tenant/m", "route/a"]);
    }

    #[test]
    fn bundle_arguments() {
        assert_eq!(parse_bundle_arg("route/orders").unwrap(), ("route".into(), "orders".into(), None));
        assert_eq!(parse_bundle_arg("route/orders@2").unwrap(), ("route".into(), "orders".into(), Some(2)));
        assert_eq!(parse_bundle_arg("route/orders@v3").unwrap(), ("route".into(), "orders".into(), Some(3)));
        assert!(parse_bundle_arg("orders").is_err());
        assert!(parse_bundle_arg("global/orders").is_err());
        assert!(parse_bundle_arg("route/orders@latest").is_err());
    }
}
