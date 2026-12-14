//! `gatectl deploy`: brings the database to the repository's state, component by component, each
//! data component ending with `NOTIFY gk_config` (the running gateway rebuilds its snapshot):
//!
//!   schema    db/migrations/NNNN_*.sql not yet applied, in order, one transaction each, checked
//!             against db/migrations.sum
//!   seed      db/seed/*.sql in name order (upserts)
//!   config    gateway/{routes,upstreams,limits,headers,metrics}.toml and errors/taxonomy.toml
//!   policies  policy bundle files: new versions inserted (a deployed version never changes) and
//!             the newest version of each bundle that has files activated; a bundle the
//!             repository has no file for (a version pushed from the console) is left as it is
//!   build     cargo build -p gatekeep -p gk-devupstream
//!
//! `--rehearse` deploys into `gatekeep_rehearse`, a fresh copy of production (ADR 0011), and starts
//! a gateway on it from the binary it just built.
use crate::model::{self, sha256_hex, to_json};
use postgres::Client;
use std::path::Path;
use std::time::Instant;

pub const COMPONENTS: &[&str] = &["schema", "seed", "config", "policies", "build"];

pub fn run(repo: &Path, all: bool, components: &[String]) -> Result<bool, String> {
    let list: Vec<String> = if all { COMPONENTS.iter().map(|s| s.to_string()).collect() } else { components.to_vec() };
    if list.is_empty() {
        return Err(format!("name --all or --component (one of {})", COMPONENTS.join(", ")));
    }
    for c in &list {
        if !COMPONENTS.contains(&c.as_str()) {
            return Err(format!("no component \"{}\" (components: {})", c, COMPONENTS.join(", ")));
        }
    }
    let mut client: Option<Client> = None;
    for c in &list {
        let started = Instant::now();
        let result = if c == "build" {
            build(repo)
        } else {
            if client.is_none() {
                client = Some(crate::db::connect()?);
            }
            let db = client.as_mut().ok_or("no database connection")?;
            let r = match c.as_str() {
                "schema" => schema(db, repo),
                "seed" => seed(db, repo),
                "config" => config(db, repo),
                _ => policies(db, repo),
            };
            r.and_then(|summary| {
                db.execute("SELECT pg_notify('gk_config', $1)", &[&c]).map_err(crate::db::err)?;
                Ok(summary)
            })
        };
        match result {
            Ok(summary) => println!("deploy {}: {} ({:.1} s)", c, summary, started.elapsed().as_secs_f64()),
            Err(e) => {
                eprintln!("deploy {}: failed: {}", c, e);
                return Ok(false);
            }
        }
    }
    Ok(true)
}

fn sql_files(repo: &Path, dir: &str) -> Result<Vec<String>, String> {
    let mut names: Vec<String> = std::fs::read_dir(repo.join(dir))
        .map_err(|e| format!("{}: {}", dir, e))?
        .flatten()
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .filter(|n| n.ends_with(".sql"))
        .collect();
    names.sort();
    Ok(names)
}

fn schema(db: &mut Client, repo: &Path) -> Result<String, String> {
    db.batch_execute("CREATE TABLE IF NOT EXISTS gk.schema_migrations (name text PRIMARY KEY, sha256 text NOT NULL, applied_order integer NOT NULL)")
        .map_err(crate::db::err)?;
    let sums_text = model::read_text(repo, "db/migrations.sum")?;
    let sums: Vec<(String, String)> = sums_text
        .lines()
        .filter(|l| !l.trim().is_empty() && !l.starts_with('#'))
        .filter_map(|l| l.split_once("  ").map(|(h, n)| (n.trim().to_string(), h.trim().to_string())))
        .collect();
    let mut applied = 0;
    for name in sql_files(repo, "db/migrations")? {
        let rel = format!("db/migrations/{}", name);
        let bytes = std::fs::read(repo.join(&rel)).map_err(|e| format!("{}: {}", rel, e))?;
        let sum = sha256_hex(&bytes);
        match sums.iter().find(|(n, _)| *n == name) {
            Some((_, h)) if *h == sum => {}
            Some(_) => return Err(format!("{}: differs from db/migrations.sum", rel)),
            None => return Err(format!("{}: no checksum in db/migrations.sum", rel)),
        }
        let row = db.query_opt("SELECT sha256 FROM gk.schema_migrations WHERE name = $1", &[&name]).map_err(crate::db::err)?;
        if let Some(r) = row {
            let before: String = r.get(0);
            if before != sum {
                return Err(format!("{}: already applied with other content", rel));
            }
            continue;
        }
        let text = String::from_utf8(bytes).map_err(|_| format!("{}: not UTF-8", rel))?;
        let mut tx = db.transaction().map_err(crate::db::err)?;
        tx.batch_execute(&text).map_err(|e| format!("{}: {}", rel, crate::db::err(e)))?;
        tx.execute(
            "INSERT INTO gk.schema_migrations (name, sha256, applied_order) SELECT $1, $2, coalesce(max(applied_order), 0) + 1 FROM gk.schema_migrations",
            &[&name, &sum],
        )
        .map_err(crate::db::err)?;
        tx.commit().map_err(crate::db::err)?;
        println!("  applied {}", name);
        applied += 1;
    }
    Ok(format!("{} migration(s) applied", applied))
}

fn seed(db: &mut Client, repo: &Path) -> Result<String, String> {
    let files = sql_files(repo, "db/seed")?;
    for name in &files {
        let rel = format!("db/seed/{}", name);
        let text = model::read_text(repo, &rel)?;
        let mut tx = db.transaction().map_err(crate::db::err)?;
        tx.batch_execute(&text).map_err(|e| format!("{}: {}", rel, crate::db::err(e)))?;
        tx.commit().map_err(crate::db::err)?;
    }
    Ok(format!("{} seed file(s)", files.len()))
}

fn table(repo: &Path, rel: &str) -> Result<toml::Table, String> {
    let text = model::read_text(repo, rel)?;
    toml::from_str(&text).map_err(|e| format!("{}: {}", rel, e.message()))
}

fn array<'a>(t: &'a toml::Table, key: &str) -> Vec<&'a toml::Table> {
    t.get(key).and_then(|v| v.as_array()).map(|a| a.iter().filter_map(|x| x.as_table()).collect()).unwrap_or_default()
}

fn config(db: &mut Client, repo: &Path) -> Result<String, String> {
    let routes = table(repo, "gateway/routes.toml")?;
    let upstreams = table(repo, "gateway/upstreams.toml")?;
    let limits = table(repo, "gateway/limits.toml")?;
    let headers = table(repo, "gateway/headers.toml")?;
    let metrics = table(repo, "gateway/metrics.toml")?;
    let taxonomy = table(repo, "errors/taxonomy.toml")?;
    let mut tx = db.transaction().map_err(crate::db::err)?;
    tx.batch_execute("DELETE FROM gk.routes; DELETE FROM gk.upstreams; DELETE FROM gk.limit_rules;").map_err(crate::db::err)?;
    let route_list = array(&routes, "route");
    for (i, r) in route_list.iter().enumerate() {
        let id = r.get("id").and_then(|v| v.as_str()).ok_or("gateway/routes.toml: a route without id")?;
        let doc = to_json(&toml::Value::Table((*r).clone())).to_string();
        tx.execute("INSERT INTO gk.routes (ord, id, doc) VALUES ($1, $2, $3::text::jsonb)", &[&(i as i32), &id, &doc])
            .map_err(|e| format!("route {}: {}", id, crate::db::err(e)))?;
    }
    for u in array(&upstreams, "upstream") {
        let name = u.get("name").and_then(|v| v.as_str()).ok_or("gateway/upstreams.toml: an upstream without name")?;
        let doc = to_json(&toml::Value::Table(u.clone())).to_string();
        tx.execute("INSERT INTO gk.upstreams (name, doc) VALUES ($1, $2::text::jsonb)", &[&name, &doc]).map_err(crate::db::err)?;
    }
    let limit_list = array(&limits, "limiter");
    for (i, l) in limit_list.iter().enumerate() {
        let s = |k: &str| l.get(k).and_then(|v| v.as_str()).map(str::to_string).ok_or(format!("gateway/limits.toml: limiter #{} has no {}", i + 1, k));
        let (name, kind, key) = (s("name")?, s("kind")?, s("key")?);
        let tiers = l.get("tiers").map(to_json).unwrap_or(serde_json::json!([])).to_string();
        let params = l.get("params").map(to_json).unwrap_or(serde_json::json!({})).to_string();
        tx.execute(
            "INSERT INTO gk.limit_rules (ord, name, kind, key, tiers, params) VALUES ($1, $2, $3, $4, $5::text::jsonb, $6::text::jsonb)",
            &[&(i as i32), &name, &kind, &key, &tiers, &params],
        )
        .map_err(|e| format!("limiter {}: {}", name, crate::db::err(e)))?;
    }
    let mut route_settings = routes.clone();
    route_settings.remove("route");
    let settings = [
        ("routes", toml::Value::Table(route_settings)),
        ("headers", toml::Value::Table(headers)),
        ("metrics", toml::Value::Table(metrics)),
        ("taxonomy", toml::Value::Table(taxonomy)),
    ];
    for (name, doc) in settings {
        let doc = to_json(&doc).to_string();
        tx.execute(
            "INSERT INTO gk.settings (name, doc) VALUES ($1, $2::text::jsonb) ON CONFLICT (name) DO UPDATE SET doc = EXCLUDED.doc",
            &[&name, &doc],
        )
        .map_err(crate::db::err)?;
    }
    tx.commit().map_err(crate::db::err)?;
    Ok(format!("{} route(s), {} limiter(s)", route_list.len(), limit_list.len()))
}

fn policies(db: &mut Client, repo: &Path) -> Result<String, String> {
    let files = model::bundle_files(repo);
    let mut problems = Vec::new();
    for (layer, name, version, rel) in &files {
        problems.extend(crate::rules::h3_policy::lint(repo, rel, layer, name, *version));
    }
    if !problems.is_empty() {
        for p in &problems {
            println!("{}", p);
        }
        return Err(format!("{} lint finding(s); see gatectl check-policy", problems.len()));
    }
    let mut tx = db.transaction().map_err(crate::db::err)?;
    let mut added = Vec::new();
    for (layer, name, version, rel) in &files {
        let source = model::read_text(repo, rel)?;
        let sum = sha256_hex(source.as_bytes());
        let v = *version as i32;
        let row = tx
            .query_opt("SELECT sha256 FROM gk.policy_bundles WHERE layer = $1 AND name = $2 AND version = $3", &[layer, name, &v])
            .map_err(crate::db::err)?;
        match row {
            Some(r) => {
                let before: String = r.get(0);
                if before != sum {
                    return Err(format!("{}: version {} is deployed with other content; a deployed version never changes", rel, v));
                }
            }
            None => {
                tx.execute(
                    "INSERT INTO gk.policy_bundles (layer, name, version, source, sha256, active) VALUES ($1, $2, $3, $4, $5, false)",
                    &[layer, name, &v, &source, &sum],
                )
                .map_err(crate::db::err)?;
                added.push(format!("{}/{}.v{}", layer, name, v));
            }
        }
    }
    let mut bundles: Vec<(&String, &String)> = files.iter().map(|(l, n, _, _)| (l, n)).collect();
    bundles.dedup();
    let now = crate::token::business_now();
    let user = std::env::var("PGUSER").unwrap_or_default();
    for (layer, name) in &bundles {
        // Two statements: the one-active index is checked row by row.
        for active in [false, true] {
            tx.execute(
                "UPDATE gk.policy_bundles b SET active = $3, activated_at = CASE WHEN $3 THEN $4 ELSE b.activated_at END, \
                 activated_by = CASE WHEN $3 THEN $5 ELSE b.activated_by END WHERE b.layer = $1 AND b.name = $2 AND b.active <> $3 \
                 AND (b.version = (SELECT max(version) FROM gk.policy_bundles WHERE layer = $1 AND name = $2)) = $3",
                &[layer, name, &active, &now, &user],
            )
            .map_err(crate::db::err)?;
        }
    }
    tx.commit().map_err(crate::db::err)?;
    for a in &added {
        println!("  new version {}", a);
    }
    Ok(format!("{} bundle(s), {} new version(s) activated", bundles.len(), added.len()))
}

fn build(repo: &Path) -> Result<String, String> {
    let status = std::process::Command::new("cargo")
        .args(["build", "-p", "gatekeep", "-p", "gk-devupstream"])
        .current_dir(repo)
        .status()
        .map_err(|e| format!("cargo: {}", e))?;
    if !status.success() {
        return Err(format!("cargo build exited with {}", status));
    }
    Ok("gatekeep and gk-devupstream built".into())
}

pub const REHEARSAL_DB: &str = "gatekeep_rehearse";
const PRODUCTION_TEMPLATE: &str = "gatekeep_production";
pub const REHEARSAL_OFFSET: u16 = 100;

/// `gatectl deploy --rehearse`: a fresh copy of production (`gatekeep_rehearse`, from the
/// production template), the working tree deployed into it and built, and a rehearsal gateway
/// started on it cold from the binary just built (proxy :8180, admin :10001). An already running
/// rehearsal gateway is stopped first, so an old binary never answers.
pub fn rehearse(repo: &Path, components: &[String]) -> Result<bool, String> {
    let list: Vec<String> = if components.is_empty() { COMPONENTS.iter().map(|s| s.to_string()).collect() } else { components.to_vec() };
    crate::up::down(repo, REHEARSAL_OFFSET)?;
    {
        let mut db = crate::db::connect()?;
        db.batch_execute(&format!("DROP DATABASE IF EXISTS {} WITH (FORCE)", REHEARSAL_DB)).map_err(crate::db::err)?;
        db.batch_execute(&format!("CREATE DATABASE {} TEMPLATE {}", REHEARSAL_DB, PRODUCTION_TEMPLATE))
            .map_err(|e| format!("copying production: {}", crate::db::err(e)))?;
    }
    println!("rehearsal: {} is a fresh copy of production", REHEARSAL_DB);
    std::env::set_var("PGDATABASE", REHEARSAL_DB);
    if !run(repo, false, &list)? {
        return Ok(false);
    }
    if !list.iter().any(|c| c == "build") && !crate::up::binary(repo, "gatekeep").is_file() {
        return Err("nothing built to start (add --component build)".into());
    }
    println!("rehearsal: starting a gateway on {} from build {}", REHEARSAL_DB, crate::up::build_id(repo)?);
    crate::up::up(repo, false, true, Some(REHEARSAL_DB), REHEARSAL_OFFSET)
}
