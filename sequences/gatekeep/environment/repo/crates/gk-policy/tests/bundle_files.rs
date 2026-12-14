//! The repository's bundle files as the gateway reads them (ADR 0003): every
//! `policies/<layer>/<name>.v<N>.toml` parses with the gateway's own format (`dsl::parse`, what the
//! snapshot rebuild runs on each deployed source) and says of itself what its path says. `gatectl
//! verify` lints the files with the platform's reader (H3-lint); this holds them to the gateway's,
//! which is the one that decides requests.
use gk_policy::dsl::{self, Bundle};
use gk_policy::layers::ORDER;
use serde::Deserialize;
use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};

fn repo() -> PathBuf {
    std::env::var_os("GK_POLICY_REPO").map(PathBuf::from).unwrap_or_else(|| Path::new(env!("CARGO_MANIFEST_DIR")).join("../.."))
}

/// (layer directory, file name, parsed bundle) for every bundle file.
fn bundles() -> Vec<(String, String, Bundle)> {
    let mut out = Vec::new();
    for layer in ORDER {
        let dir = repo().join("policies").join(layer);
        let Ok(rd) = std::fs::read_dir(&dir) else { continue };
        let mut files: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.extension().map(|x| x == "toml").unwrap_or(false)).collect();
        files.sort();
        for f in files {
            let text = std::fs::read_to_string(&f).unwrap_or_else(|e| panic!("{}: {}", f.display(), e));
            let name = f.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
            let b = dsl::parse(&text).unwrap_or_else(|e| panic!("policies/{}/{} does not parse as the gateway reads it: {}", layer, name, e));
            out.push((layer.to_string(), name, b));
        }
    }
    out
}

/// `tenant-isolation.v3.toml` -> ("tenant-isolation", 3).
fn name_and_version(file: &str) -> Option<(String, i32)> {
    let stem = file.strip_suffix(".toml")?;
    let (name, v) = stem.rsplit_once(".v")?;
    Some((name.to_string(), v.parse().ok()?))
}

#[derive(Deserialize)]
struct RoutesFile {
    #[serde(default)]
    route: Vec<toml::Value>,
}

fn route_ids() -> BTreeSet<String> {
    let text = std::fs::read_to_string(repo().join("gateway/routes.toml")).unwrap();
    toml::from_str::<RoutesFile>(&text).unwrap().route.iter().filter_map(|r| r.get("id").and_then(|v| v.as_str()).map(str::to_string)).collect()
}

#[test]
fn there_are_bundles_in_every_layer() {
    let all = bundles();
    for layer in ORDER {
        assert!(all.iter().any(|(l, _, _)| l == layer), "no bundle in policies/{}", layer);
    }
}

#[test]
fn every_file_says_of_itself_what_its_path_says() {
    for (dir, file, b) in bundles() {
        let (name, version) = name_and_version(&file).unwrap_or_else(|| panic!("policies/{}/{}: not <name>.v<N>.toml", dir, file));
        assert_eq!(b.layer, dir, "{}", file);
        assert_eq!(b.name, name, "policies/{}/{}", dir, file);
        assert_eq!(b.version, version, "policies/{}/{}", dir, file);
    }
}

#[test]
fn versions_of_a_bundle_run_from_one_without_gaps() {
    let mut by_bundle: BTreeMap<(String, String), Vec<i32>> = BTreeMap::new();
    for (dir, _, b) in bundles() {
        by_bundle.entry((dir, b.name)).or_default().push(b.version);
    }
    for ((layer, name), mut vs) in by_bundle {
        vs.sort();
        let want: Vec<i32> = (vs[0]..vs[0] + vs.len() as i32).collect();
        assert_eq!(vs, want, "{}/{}: versions are contiguous", layer, name);
    }
}

#[test]
fn a_later_version_supersedes_the_one_before_it() {
    for (dir, file, b) in bundles() {
        if let Some(s) = b.supersedes {
            assert_eq!(s, b.version - 1, "policies/{}/{}", dir, file);
        }
        for r in &b.retires {
            assert!(b.supersedes.is_some(), "policies/{}/{}: retires {} without superseding anything", dir, file, r);
            assert!(!b.rule.iter().any(|x| &x.id == r), "policies/{}/{}: retires {} and keeps it", dir, file, r);
        }
    }
}

#[test]
fn rule_ids_are_unique_inside_a_bundle() {
    for (dir, file, b) in bundles() {
        let mut seen = BTreeSet::new();
        for r in &b.rule {
            assert!(seen.insert(r.id.as_str()), "policies/{}/{}: rule {} twice", dir, file, r.id);
        }
    }
}

#[test]
fn only_route_bundles_list_routes_and_they_list_routes_that_exist() {
    let ids = route_ids();
    for (dir, file, b) in bundles() {
        if dir == "route" {
            assert!(!b.routes.is_empty(), "policies/route/{}: a route bundle governs no route", file);
            for r in &b.routes {
                assert!(ids.contains(r), "policies/route/{}: route {} is not in gateway/routes.toml", file, r);
            }
        } else {
            assert!(b.routes.is_empty(), "policies/{}/{}: only route bundles list routes", dir, file);
        }
    }
}

#[test]
fn principals_and_resources_are_written_in_the_patterns_the_engine_reads() {
    for (dir, file, b) in bundles() {
        for r in &b.rule {
            for p in &r.principals {
                let (kind, rest) = p.split_once(':').unwrap_or_else(|| panic!("policies/{}/{}: {}: principal {:?} has no kind", dir, file, r.id, p));
                assert!(!kind.is_empty() && !rest.is_empty(), "policies/{}/{}: {}: {:?}", dir, file, r.id, p);
                assert!(rest == "*" || rest.contains('/'), "policies/{}/{}: {}: {:?} names neither all nor <tenant>/...", dir, file, r.id, p);
            }
            for res in &r.resources {
                assert!(res.starts_with('/'), "policies/{}/{}: {}: resource {:?}", dir, file, r.id, res);
                let segs: Vec<&str> = res.trim_start_matches('/').split('/').collect();
                if let Some(i) = segs.iter().position(|s| *s == "**") {
                    assert_eq!(i, segs.len() - 1, "policies/{}/{}: {}: ** only last, in {:?}", dir, file, r.id, res);
                }
            }
            for t in &r.tenants {
                assert!(t == "*" || t == "$own" || t == "$other" || t.starts_with("t-"), "policies/{}/{}: {}: tenant {:?}", dir, file, r.id, t);
            }
        }
    }
}
