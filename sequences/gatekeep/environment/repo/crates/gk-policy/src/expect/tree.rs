//! The repository as a deploy would leave the gateway: the newest version of every bundle under
//! `policies/<layer>/`, in the layers' evaluation order, and the routes of `gateway/routes.toml`.
//!
//! Rules become `CompiledRule`s as they are written. Nothing here checks them against a running
//! system (kinds, the scope catalog, supersession): that is the gateway's compiler (compile.rs),
//! which needs the database. A version the gateway would refuse is tested as written, so its
//! suite says what it would decide once it is accepted.
use super::Problem;
use crate::compile::{CompiledBundle, CompiledRule};
use crate::dsl::{self, Bundle, Effect};
use crate::layers::ORDER;
use gk_core::config::{ConfigRows, RouteDef};
use gk_core::snapshot::Snapshot;
use serde::Deserialize;
use std::collections::BTreeMap;
use std::path::Path;

/// One bundle file: `policies/<layer>/<name>.v<N>.toml`.
#[derive(Debug, Clone)]
pub struct BundleFile {
    pub layer: String,
    pub name: String,
    pub version: i32,
    /// Relative to the repository.
    pub path: String,
    pub bundle: Bundle,
}

#[derive(Debug, Deserialize)]
struct RoutesFile {
    #[serde(default)]
    route: Vec<RouteDef>,
}

pub struct Tree {
    /// Every version of every bundle that parses, by `<layer>/<name>`, oldest first.
    pub versions: BTreeMap<String, Vec<BundleFile>>,
    /// What the engine evaluates: the newest version of each bundle, by layer in order.
    pub layers: Vec<(&'static str, Vec<CompiledBundle>)>,
    /// A snapshot that holds the routes only; it answers route lookups the way the gateway's does.
    pub routes: Snapshot,
    /// Bundle files that could not be read, parsed or named; the bundle is then tested on the
    /// versions that could.
    pub problems: Vec<Problem>,
}

impl Tree {
    /// Read `repo`. Fails only when the routes cannot be read: without them no case can run.
    pub fn load(repo: &Path) -> Result<Tree, Vec<Problem>> {
        let routes = load_routes(repo).map_err(|p| vec![p])?;
        let (versions, problems) = load_bundles(repo);
        let mut layers: Vec<(&'static str, Vec<CompiledBundle>)> = Vec::new();
        for layer in ORDER {
            let mut bundles: Vec<CompiledBundle> = versions
                .values()
                .filter_map(|v| v.last())
                .filter(|f| f.layer == layer)
                .map(as_compiled)
                .collect();
            // The gateway's order inside a layer (gk.policy_bundles by layer, name): it decides
            // which of two matching allows is reported.
            bundles.sort_by(|a, b| a.name.cmp(&b.name));
            layers.push((layer, bundles));
        }
        let mut rows = ConfigRows::default();
        rows.routes = routes;
        Ok(Tree { versions, layers, routes: Snapshot::from_rows(0, rows), problems })
    }

    /// The bundles the engine evaluates, in order.
    pub fn bundles(&self) -> impl Iterator<Item = &CompiledBundle> {
        self.layers.iter().flat_map(|(_, b)| b.iter())
    }

    /// The newest version of `<layer>/<name>`.
    pub fn newest(&self, bundle: &str) -> Option<&BundleFile> {
        self.versions.get(bundle).and_then(|v| v.last())
    }

    pub fn route(&self, id: &str) -> Option<&RouteDef> {
        self.routes.rows.routes.iter().find(|r| r.id == id)
    }
}

/// The rules as written, in the shape the engine evaluates.
fn as_compiled(f: &BundleFile) -> CompiledBundle {
    let mut c = CompiledBundle::empty(&f.layer, &f.name, f.version);
    c.routes = f.bundle.routes.clone();
    c.rules = f
        .bundle
        .rule
        .iter()
        .map(|r| CompiledRule {
            id: r.id.clone(),
            allow: r.effect == Effect::Allow,
            principals: r.principals.clone(),
            scopes: r.scopes.clone(),
            tenants: r.tenants.clone(),
            actions: r.actions.clone(),
            resources: r.resources.clone(),
        })
        .collect();
    c
}

fn load_routes(repo: &Path) -> Result<Vec<RouteDef>, Problem> {
    let rel = "gateway/routes.toml";
    let text = std::fs::read_to_string(repo.join(rel)).map_err(|e| Problem::new(rel, format!("cannot read: {}", e)))?;
    let file: RoutesFile = toml::from_str(&text).map_err(|e| Problem::new(rel, e.to_string().replace('\n', " ")))?;
    if file.route.is_empty() {
        return Err(Problem::new(rel, "has no routes"));
    }
    Ok(file.route)
}

/// `<name>.v<N>.toml` -> (`name`, N).
pub fn split_file_name(file: &str) -> Option<(&str, i32)> {
    let stem = file.strip_suffix(".toml")?;
    let (name, v) = stem.rsplit_once(".v")?;
    let version = v.parse::<i32>().ok().filter(|v| *v > 0)?;
    if name.is_empty() {
        return None;
    }
    Some((name, version))
}

fn load_bundles(repo: &Path) -> (BTreeMap<String, Vec<BundleFile>>, Vec<Problem>) {
    let mut versions: BTreeMap<String, Vec<BundleFile>> = BTreeMap::new();
    let mut problems = Vec::new();
    for layer in ORDER {
        let dir = repo.join("policies").join(layer);
        let Ok(entries) = std::fs::read_dir(&dir) else { continue };
        let mut files: Vec<String> = entries.flatten().map(|e| e.file_name().to_string_lossy().into_owned()).filter(|f| f.ends_with(".toml")).collect();
        files.sort();
        for file in files {
            let rel = format!("policies/{}/{}", layer, file);
            let Some((name, version)) = split_file_name(&file) else {
                problems.push(Problem::new(&rel, "is not <name>.v<N>.toml"));
                continue;
            };
            let text = match std::fs::read_to_string(dir.join(&file)) {
                Ok(t) => t,
                Err(e) => {
                    problems.push(Problem::new(&rel, format!("cannot read: {}", e)));
                    continue;
                }
            };
            let bundle = match dsl::parse(&text) {
                Ok(b) => b,
                Err(e) => {
                    problems.push(Problem::new(&rel, format!("does not parse: {}", e)));
                    continue;
                }
            };
            if bundle.layer != layer || bundle.name != name || bundle.version != version {
                problems.push(Problem::new(
                    &rel,
                    format!("says {}/{} v{}; the file name says {}/{} v{}", bundle.layer, bundle.name, bundle.version, layer, name, version),
                ));
                continue;
            }
            versions.entry(format!("{}/{}", layer, name)).or_default().push(BundleFile { layer: layer.to_string(), name: name.to_string(), version, path: rel, bundle });
        }
    }
    for files in versions.values_mut() {
        files.sort_by_key(|f| f.version);
    }
    (versions, problems)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bundle_file_names() {
        assert_eq!(split_file_name("bulk.v2.toml"), Some(("bulk", 2)));
        assert_eq!(split_file_name("tenant-isolation.v12.toml"), Some(("tenant-isolation", 12)));
        assert_eq!(split_file_name("bulk.toml"), None);
        assert_eq!(split_file_name("bulk.v0.toml"), None);
        assert_eq!(split_file_name("bulk.vx.toml"), None);
        assert_eq!(split_file_name(".v1.toml"), None);
    }
}
