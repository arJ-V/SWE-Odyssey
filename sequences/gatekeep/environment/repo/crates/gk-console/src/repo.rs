//! The repository's policy files, as the console compares them with what is deployed: the bundle
//! files `policies/<layer>/<name>.v<N>.toml` and the lock `policies/bundles.lock` (ADR 0003).
//! Read-only, and read at every request: the working tree changes under a running console.
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BundleFile {
    pub layer: String,
    pub name: String,
    pub version: i32,
    pub path: PathBuf,
    /// sha256 of the file's bytes, hex (as `gatectl deploy` stores it and the lock records it).
    pub sha256: String,
}

/// `<name>.v<N>.toml` to `(name, N)`.
pub fn parse_file_name(file: &str) -> Option<(String, i32)> {
    let stem = file.strip_suffix(".toml")?;
    let (name, v) = stem.rsplit_once(".v")?;
    if name.is_empty() || v.is_empty() || !v.chars().all(|c| c.is_ascii_digit()) {
        return None;
    }
    Some((name.to_string(), v.parse().ok()?))
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    crate::random::to_hex(&Sha256::digest(bytes))
}

/// Every bundle file under `<repo>/policies/<layer>/`, ordered by layer, name and version.
pub fn bundle_files(repo: &Path) -> Vec<BundleFile> {
    let mut out = Vec::new();
    for layer in crate::ids::LAYERS {
        let dir = repo.join("policies").join(layer);
        let Ok(entries) = std::fs::read_dir(&dir) else { continue };
        for e in entries.flatten() {
            let path = e.path();
            let Some(file) = path.file_name().and_then(|f| f.to_str()) else { continue };
            let Some((name, version)) = parse_file_name(file) else { continue };
            let Ok(bytes) = std::fs::read(&path) else { continue };
            out.push(BundleFile { layer: layer.to_string(), name, version, sha256: sha256_hex(&bytes), path });
        }
    }
    let order = |l: &str| crate::ids::LAYERS.iter().position(|x| *x == l).unwrap_or(9);
    out.sort_by(|a, b| (order(&a.layer), &a.name, a.version).cmp(&(order(&b.layer), &b.name, b.version)));
    out
}

/// `policies/bundles.lock`: `"<layer>/<name>.v<N>" = "<sha256>"` under `[bundles]`.
pub fn lock(repo: &Path) -> Result<BTreeMap<String, String>, String> {
    let path = repo.join("policies").join("bundles.lock");
    let text = match std::fs::read_to_string(&path) {
        Ok(t) => t,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(BTreeMap::new()),
        Err(e) => return Err(format!("{}: {}", path.display(), e)),
    };
    parse_lock(&text).map_err(|e| format!("{}: {}", path.display(), e))
}

pub fn parse_lock(text: &str) -> Result<BTreeMap<String, String>, String> {
    #[derive(serde::Deserialize)]
    struct Lock {
        #[serde(default)]
        bundles: BTreeMap<String, String>,
    }
    let l: Lock = toml::from_str(text).map_err(|e| e.message().to_string())?;
    Ok(l.bundles)
}

/// The lock's key of a bundle version.
pub fn lock_key(layer: &str, name: &str, version: i32) -> String {
    format!("{}/{}.v{}", layer, name, version)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn file_names() {
        assert_eq!(parse_file_name("orders.v1.toml"), Some(("orders".to_string(), 1)));
        assert_eq!(parse_file_name("tenant-isolation.v12.toml"), Some(("tenant-isolation".to_string(), 12)));
        assert_eq!(parse_file_name("orders.toml"), None);
        assert_eq!(parse_file_name("orders.vx.toml"), None);
        assert_eq!(parse_file_name(".v1.toml"), None);
        assert_eq!(parse_file_name("orders.v1.toml.bak"), None);
    }

    #[test]
    fn lock_entries() {
        let text = "# comment\n[bundles]\n\"route/orders.v1\" = \"aa\"\n\"tenant/isolation.v2\" = \"bb\"\n";
        let l = parse_lock(text).unwrap();
        assert_eq!(l.get(&lock_key("route", "orders", 1)).map(String::as_str), Some("aa"));
        assert_eq!(l.len(), 2);
        assert!(parse_lock("[bundles\n").is_err());
        assert!(parse_lock("").unwrap().is_empty());
    }

    #[test]
    fn reads_a_policies_tree() {
        let root = std::env::temp_dir().join(format!("gk-console-repo-{}", std::process::id()));
        std::fs::create_dir_all(root.join("policies/route")).unwrap();
        std::fs::create_dir_all(root.join("policies/platform")).unwrap();
        std::fs::write(root.join("policies/route/orders.v2.toml"), "b").unwrap();
        std::fs::write(root.join("policies/route/orders.v1.toml"), "a").unwrap();
        std::fs::write(root.join("policies/route/README"), "x").unwrap();
        std::fs::write(root.join("policies/platform/sync.v1.toml"), "c").unwrap();
        std::fs::write(root.join("policies/bundles.lock"), "[bundles]\n\"route/orders.v1\" = \"x\"\n").unwrap();
        let files = bundle_files(&root);
        let names: Vec<String> = files.iter().map(|f| lock_key(&f.layer, &f.name, f.version)).collect();
        assert_eq!(names, vec!["platform/sync.v1", "route/orders.v1", "route/orders.v2"]);
        assert_eq!(files[1].sha256, sha256_hex(b"a"));
        assert_eq!(lock(&root).unwrap().len(), 1);
        std::fs::remove_dir_all(&root).unwrap();
        assert!(lock(&root).unwrap().is_empty(), "no lock file: no entries");
    }
}
