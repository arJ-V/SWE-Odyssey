//! `gatectl verify`: every rule of the gate (rules/), over the repository. Each finding is one line
//! on stdout, `FAIL <rule>  <where>: <what>`; a summary goes to stderr; exit 1 on any finding.
use crate::rules::{self, Ctx, Finding, Workspace};
use serde::Deserialize;
use std::path::{Path, PathBuf};

#[derive(Deserialize, Default)]
struct Release {
    #[serde(default)]
    crates: Vec<String>,
}

#[derive(Deserialize)]
struct Exempt {
    rule: String,
    path: String,
}

#[derive(Deserialize, Default)]
struct Allowlist {
    #[serde(default)]
    release: Release,
    #[serde(default)]
    exempt: Vec<Exempt>,
}

pub fn run(repo: &Path, gate: Option<&Path>) -> Result<bool, String> {
    let gate: PathBuf = gate.map(Path::to_path_buf).unwrap_or_else(|| repo.join("gate"));
    let text = std::fs::read_to_string(gate.join("allowlist.toml")).map_err(|e| format!("{}/allowlist.toml: {}", gate.display(), e))?;
    let allow: Allowlist = toml::from_str(&text).map_err(|e| format!("allowlist.toml: {}", e.message()))?;
    if allow.release.crates.is_empty() {
        return Err("allowlist.toml: no release crates".into());
    }
    let ctx = Ctx { repo, gate: &gate, ws: Workspace::load(repo, &allow.release.crates) };
    let findings: Vec<Finding> = rules::run_all(&ctx)
        .into_iter()
        .filter(|f| !allow.exempt.iter().any(|x| x.rule == f.rule && f.place.starts_with(&x.path)))
        .collect();
    for f in &findings {
        println!("{}", f);
    }
    eprintln!("verify: {} rule(s), {} finding(s)", rules::RULES.len(), findings.len());
    Ok(findings.is_empty())
}
