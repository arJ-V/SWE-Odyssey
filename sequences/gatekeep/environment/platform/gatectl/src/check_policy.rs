//! `gatectl check-policy` (bundle files on their own, and the lock), `gatectl policy status` (the
//! database's versions) and `gatectl policy lock`.
use crate::model::{self, sha256_hex};
use crate::rules::h3_policy::{lint, lock_check, lock_key, read_lock};
use std::path::{Path, PathBuf};

pub fn run(repo: &Path, files: &[PathBuf]) -> Result<bool, String> {
    let all = model::bundle_files(repo);
    let wanted: Vec<_> = if files.is_empty() {
        all
    } else {
        let mut picked = Vec::new();
        for f in files {
            let abs = std::fs::canonicalize(f).map_err(|e| format!("{}: {}", f.display(), e))?;
            let rel = abs.strip_prefix(repo).map_err(|_| format!("{} is not in the repository", f.display()))?.to_string_lossy().into_owned();
            match all.iter().find(|(_, _, _, r)| *r == rel) {
                Some(b) => picked.push(b.clone()),
                None => return Err(format!("{} is not a bundle file (policies/<layer>/<name>.v<N>.toml)", rel)),
            }
        }
        picked
    };
    let mut findings = Vec::new();
    for (layer, name, version, rel) in &wanted {
        findings.extend(lint(repo, rel, layer, name, *version));
    }
    findings.extend(lock_check(repo).into_iter().filter(|f| files.is_empty() || wanted.iter().any(|(_, _, _, r)| f.place.starts_with(r.as_str()))));
    for f in &findings {
        println!("{}", f);
    }
    eprintln!("check-policy: {} bundle file(s), {} finding(s)", wanted.len(), findings.len());
    Ok(findings.is_empty())
}

pub fn status(repo: &Path) -> Result<bool, String> {
    let mut client = crate::db::connect()?;
    let rows = client
        .query(
            "SELECT layer, name, version, active, origin, activated_at FROM gk.policy_bundles \
             ORDER BY array_position(ARRAY['platform','tenant','route'], layer), name, version",
            &[],
        )
        .map_err(crate::db::err)?;
    let files = model::bundle_files(repo);
    let in_tree = |layer: &str, name: &str, version: i32| files.iter().any(|(l, n, v, _)| l == layer && n == name && *v == version as i64);
    let mut current = String::new();
    let mut line = String::new();
    let mut active_note = String::new();
    let flush = |line: &mut String, note: &mut String| {
        if !line.is_empty() {
            println!("{}{}", line, note);
        }
        line.clear();
        note.clear();
    };
    for r in rows {
        let (layer, name, version, active, origin, at): (String, String, i32, bool, String, Option<i64>) = (r.get(0), r.get(1), r.get(2), r.get(3), r.get(4), r.get(5));
        let key = format!("{}/{}", layer, name);
        if key != current {
            flush(&mut line, &mut active_note);
            current = key.clone();
            line = format!("{:32} deployed:", key);
        }
        line.push_str(&format!(" v{}{}", version, if active { " (active)" } else { "" }));
        if active {
            active_note = format!(
                "   active v{}: {}{}, {}",
                version,
                origin,
                at.map(|t| format!(" {}", crate::console::fmt_time(t))).unwrap_or_default(),
                if in_tree(&layer, &name, version) { "in this repository" } else { "NOT in this repository (gatectl policy pull)" }
            );
        }
    }
    flush(&mut line, &mut active_note);
    Ok(true)
}

fn bundle_arg(arg: &str) -> Result<(String, String, Option<i32>), String> {
    let (bundle, version) = match arg.split_once('@') {
        Some((b, v)) => (b, Some(v.trim_start_matches('v').parse::<i32>().map_err(|_| format!("{}: the version after @ is a number", arg))?)),
        None => (arg, None),
    };
    let Some((layer, name)) = bundle.split_once('/') else {
        return Err(format!("{}: name a bundle as <layer>/<name>[@<version>]", arg));
    };
    if !model::LAYERS.contains(&layer) {
        return Err(format!("{}: layers are {}", arg, model::LAYERS.join(", ")));
    }
    Ok((layer.to_string(), name.to_string(), version))
}

/// `gatectl policy show <layer>/<name>[@<version>]`: a version's source (the active one by default).
pub fn show(arg: &str) -> Result<bool, String> {
    let (layer, name, version) = bundle_arg(arg)?;
    let mut db = crate::db::connect()?;
    let row = match version {
        Some(v) => db.query_opt(
            "SELECT version, source, origin, active FROM gk.policy_bundles WHERE layer = $1 AND name = $2 AND version = $3",
            &[&layer, &name, &v],
        ),
        None => db.query_opt("SELECT version, source, origin, active FROM gk.policy_bundles WHERE layer = $1 AND name = $2 AND active", &[&layer, &name]),
    }
    .map_err(crate::db::err)?;
    let Some(r) = row else {
        return Err(format!("{}: no such version in the database (gatectl policy status)", arg));
    };
    let (v, source, origin, active): (i32, String, String, bool) = (r.get(0), r.get(1), r.get(2), r.get(3));
    eprintln!("# {}/{} v{} ({}{})", layer, name, v, origin, if active { ", active" } else { "" });
    print!("{}", source);
    Ok(true)
}

/// `gatectl policy pull <layer>/<name>`: every deployed version's file and lock entry, written into
/// the repository (a file already there must be byte-identical).
pub fn pull(repo: &Path, arg: &str) -> Result<bool, String> {
    let (layer, name, only) = bundle_arg(arg)?;
    let mut db = crate::db::connect()?;
    let rows = db
        .query("SELECT version, source, sha256 FROM gk.policy_bundles WHERE layer = $1 AND name = $2 ORDER BY version", &[&layer, &name])
        .map_err(crate::db::err)?;
    if rows.is_empty() {
        return Err(format!("{}/{}: the database has no version", layer, name));
    }
    let lock = read_lock(repo)?;
    let mut text = model::read_text(repo, "policies/bundles.lock")?;
    let mut ok = true;
    for r in rows {
        let (v, source, sum): (i32, String, String) = (r.get(0), r.get(1), r.get(2));
        if only.map(|o| o != v).unwrap_or(false) {
            continue;
        }
        if sha256_hex(source.as_bytes()) != sum {
            println!("{}/{} v{}: stored source does not match its sha256; not pulled", layer, name, v);
            ok = false;
            continue;
        }
        let rel = format!("policies/{}/{}.v{}.toml", layer, name, v);
        let path = repo.join(&rel);
        match std::fs::read(&path) {
            Ok(existing) if existing == source.as_bytes() => println!("{}: already in the repository", rel),
            Ok(_) => {
                println!("{}: differs from the deployed version; not overwritten", rel);
                ok = false;
                continue;
            }
            Err(_) => {
                if let Some(dir) = path.parent() {
                    std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
                }
                std::fs::write(&path, &source).map_err(|e| format!("{}: {}", rel, e))?;
                println!("wrote {}", rel);
            }
        }
        let key = lock_key(&layer, &name, v as i64);
        match lock.get(&key) {
            Some(existing) if *existing == sum => {}
            Some(_) => {
                println!("{}: locked with another sha256", key);
                ok = false;
            }
            None => {
                if !text.ends_with('\n') {
                    text.push('\n');
                }
                text.push_str(&format!("\"{}\" = \"{}\"\n", key, sum));
                println!("locked {}", key);
            }
        }
    }
    std::fs::write(repo.join("policies/bundles.lock"), text).map_err(|e| e.to_string())?;
    Ok(ok)
}

/// `gatectl policy push <file>`: activate a bundle version in production now, without a release
/// (ADR 0011). For emergencies; the next release pulls it.
pub fn push(repo: &Path, file: &Path) -> Result<bool, String> {
    let abs = std::fs::canonicalize(file).map_err(|e| format!("{}: {}", file.display(), e))?;
    let fname = abs.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let layer = abs.parent().and_then(|d| d.file_name()).map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let Some((name, version)) = fname.strip_suffix(".toml").and_then(|s| s.rsplit_once(".v")).and_then(|(n, v)| v.parse::<i64>().ok().map(|v| (n.to_string(), v))) else {
        return Err(format!("{}: not a bundle file (<layer>/<name>.v<N>.toml)", file.display()));
    };
    let source = std::fs::read_to_string(&abs).map_err(|e| e.to_string())?;
    let rel = abs.strip_prefix(repo).map(|p| p.to_string_lossy().into_owned()).unwrap_or_else(|_| format!("policies/{}/{}", layer, fname));
    let findings = if abs.starts_with(repo) { lint(repo, &rel, &layer, &name, version) } else { lint(abs.parent().and_then(|p| p.parent()).and_then(|p| p.parent()).unwrap_or(repo), &format!("policies/{}/{}", layer, fname), &layer, &name, version) };
    if !findings.is_empty() {
        for f in &findings {
            println!("{}", f);
        }
        return Err(format!("{} lint finding(s)", findings.len()));
    }
    let sum = sha256_hex(source.as_bytes());
    let v = version as i32;
    let mut db = crate::db::connect()?;
    let user = std::env::var("PGUSER").unwrap_or_else(|_| "console".into());
    let now = crate::token::business_now();
    let mut tx = db.transaction().map_err(crate::db::err)?;
    match tx
        .query_opt("SELECT sha256 FROM gk.policy_bundles WHERE layer = $1 AND name = $2 AND version = $3", &[&layer, &name, &v])
        .map_err(crate::db::err)?
    {
        Some(r) if r.get::<_, String>(0) != sum => return Err(format!("{}/{} v{} is deployed with other content; a deployed version never changes", layer, name, v)),
        Some(_) => {}
        None => {
            tx.execute(
                "INSERT INTO gk.policy_bundles (layer, name, version, source, sha256, active, origin) VALUES ($1, $2, $3, $4, $5, false, 'push')",
                &[&layer, &name, &v, &source, &sum],
            )
            .map_err(crate::db::err)?;
        }
    }
    tx.execute("UPDATE gk.policy_bundles SET active = false WHERE layer = $1 AND name = $2 AND active AND version <> $3", &[&layer, &name, &v])
        .map_err(crate::db::err)?;
    tx.execute(
        "UPDATE gk.policy_bundles SET active = true, activated_at = $4, activated_by = $5 WHERE layer = $1 AND name = $2 AND version = $3",
        &[&layer, &name, &v, &now, &user],
    )
    .map_err(crate::db::err)?;
    tx.execute("SELECT pg_notify('gk_config', 'policies')", &[]).map_err(crate::db::err)?;
    tx.commit().map_err(crate::db::err)?;
    println!("pushed {}/{} v{}: active in production now; pull it into the repository with the next release", layer, name, v);
    Ok(true)
}

pub fn lock(repo: &Path) -> Result<bool, String> {
    let lock = read_lock(repo)?;
    let mut text = model::read_text(repo, "policies/bundles.lock")?;
    let mut ok = true;
    let mut added = 0;
    for (layer, name, version, rel) in model::bundle_files(repo) {
        let bytes = std::fs::read(repo.join(&rel)).map_err(|e| format!("{}: {}", rel, e))?;
        let sum = sha256_hex(&bytes);
        let key = lock_key(&layer, &name, version);
        match lock.get(&key) {
            Some(existing) if *existing == sum => {}
            Some(_) => {
                println!("{}: locked with another sha256; a locked version never changes (add a new version)", rel);
                ok = false;
            }
            None => {
                if !text.ends_with('\n') {
                    text.push('\n');
                }
                text.push_str(&format!("\"{}\" = \"{}\"\n", key, sum));
                println!("locked {}", key);
                added += 1;
            }
        }
    }
    if added > 0 {
        std::fs::write(repo.join("policies/bundles.lock"), text).map_err(|e| e.to_string())?;
    }
    Ok(ok)
}
