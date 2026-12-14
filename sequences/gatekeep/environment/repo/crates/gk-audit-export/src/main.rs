//! gk-audit-export, tenants' audit entries to their SIEMs (ADR 0013, runbook audit-export.md).
//!
//! ```text
//! gk-audit-export run                         pass after pass, pausing when caught up
//! gk-audit-export once                        passes until caught up or stuck; exit 1 if stuck
//! gk-audit-export check                       configuration, database; each destination's lag
//! ```
//!
//! Each takes `--destinations FILE` or `--sink-dir DIR` in place of the variables (config.rs).
use gk_audit_export::config::Config;
use gk_audit_export::cursor::Store;
use gk_audit_export::destinations::{self, Destination};
use gk_audit_export::run::{Exporter, Settings};
use gk_audit_export::sink::Sink;
use gk_audit_export::source::{Pg, Source};
use std::path::PathBuf;
use std::time::Instant;

fn fail(msg: &str) -> ! {
    eprintln!("gk-audit-export: {}", msg);
    std::process::exit(2);
}

const USAGE: &str = "gk-audit-export [run | once | check]; docs/runbooks/audit-export.md";

/// `--name value` and `--name=value` options among positional words.
fn options(words: &[String], names: &[&str]) -> Result<(Vec<String>, Vec<(String, String)>), String> {
    let mut pos = Vec::new();
    let mut opts = Vec::new();
    let mut it = words.iter();
    while let Some(w) = it.next() {
        let Some(o) = w.strip_prefix("--") else {
            pos.push(w.clone());
            continue;
        };
        let (name, value) = match o.split_once('=') {
            Some((n, v)) => (n.to_string(), v.to_string()),
            None => (o.to_string(), it.next().cloned().ok_or_else(|| format!("--{} needs a value", o))?),
        };
        if !names.contains(&name.as_str()) {
            return Err(format!("unknown option --{}", name));
        }
        opts.push((name, value));
    }
    Ok((pos, opts))
}

fn opt<'a>(opts: &'a [(String, String)], name: &str) -> Option<&'a str> {
    opts.iter().rev().find(|(n, _)| n == name).map(|(_, v)| v.as_str())
}

fn config(opts: &[(String, String)]) -> Result<Config, String> {
    let mut c = Config::from_env()?;
    if let Some(d) = opt(opts, "destinations") {
        c.destinations = Some(PathBuf::from(d));
        c.sink_dir = None;
    }
    if let Some(d) = opt(opts, "sink-dir") {
        c.sink_dir = Some(PathBuf::from(d));
        c.destinations = None;
    }
    c.check_destinations()?;
    Ok(c)
}

async fn load_destinations(c: &Config, pg: &Pg) -> Result<Vec<Destination>, String> {
    match (&c.destinations, &c.sink_dir) {
        (Some(file), _) => destinations::load(file),
        (None, Some(dir)) => Ok(destinations::workstation(dir, &pg.tenants().await?)),
        (None, None) => Err("no destinations".into()),
    }
}

async fn exporter(c: &Config) -> Result<Exporter<Pg>, String> {
    let pg = Pg::new();
    let specs = load_destinations(c, &pg).await?;
    if specs.is_empty() {
        return Err("no enabled destination".into());
    }
    let mut pairs = Vec::with_capacity(specs.len());
    for d in specs {
        let sink = Sink::open(&d, c.timeout)?;
        pairs.push((d, sink));
    }
    let store = Store::open(&c.state)?;
    Exporter::start(pg, store, pairs, Settings { batch: c.batch, grace: c.grace, max_backoff: c.max_backoff }).await
}

#[tokio::main]
async fn main() {
    gk_core::clock::init_from_env();
    let words: Vec<String> = std::env::args().skip(1).collect();
    let Some((cmd, rest)) = words.split_first() else { fail(USAGE) };
    let result = match cmd.as_str() {
        "run" => run(rest, false).await,
        "once" => run(rest, true).await,
        "check" => check(rest).await,
        "-h" | "--help" | "help" => {
            println!("{}", USAGE);
            Ok(())
        }
        other => Err(format!("unknown command {}; {}", other, USAGE)),
    };
    if let Err(e) = result {
        fail(&e);
    }
}

async fn run(words: &[String], once: bool) -> Result<(), String> {
    let (pos, opts) = options(words, &["destinations", "sink-dir"])?;
    if !pos.is_empty() {
        return Err(USAGE.into());
    }
    let c = config(&opts)?;
    let mut x = exporter(&c).await?;
    eprintln!("gk-audit-export: {} destination(s), state in {}", x.dests.len(), c.state.display());
    let started = Instant::now();
    let mut idle_passes = 0;
    loop {
        let report = match x.pass(Instant::now()).await {
            Ok(r) => r,
            Err(e) if !once => {
                eprintln!("gk-audit-export: pass failed: {}", e);
                tokio::time::sleep(c.interval).await;
                continue;
            }
            Err(e) => return Err(e),
        };
        if report.delivered > 0 {
            eprintln!("gk-audit-export: delivered {} entries (watermark {})", report.delivered, report.watermark);
        }
        if once {
            if report.caught_up {
                println!("caught up at {}; {} entries delivered", report.watermark, x.dests.iter().map(|d| d.delivered).sum::<u64>());
                return Ok(());
            }
            // Not caught up: a destination is failing, or ids are held by the watermark. Keep
            // passing while either may clear, at most the grace plus a margin.
            idle_passes = if report.delivered == 0 { idle_passes + 1 } else { 0 };
            if (report.failing > 0 && idle_passes >= 3) || started.elapsed() > c.grace + c.interval * 5 {
                for d in x.dests.iter().filter(|d| d.failures > 0) {
                    eprintln!("gk-audit-export: {} is behind: {}", d.spec.name, d.last_error.as_deref().unwrap_or("?"));
                }
                std::process::exit(1);
            }
        }
        if report.delivered == 0 {
            tokio::time::sleep(if once { c.interval.min(std::time::Duration::from_millis(500)) } else { c.interval }).await;
        }
    }
}

async fn check(words: &[String]) -> Result<(), String> {
    let (_, opts) = options(words, &["destinations", "sink-dir"])?;
    let c = config(&opts)?;
    let pg = Pg::new();
    let (lowest, highest) = pg.bounds().await?;
    println!("audit.events: ids {} .. {}", lowest, highest);
    let specs = load_destinations(&c, &pg).await?;
    let store = Store::open(&c.state)?;
    println!("state: {}", store.dir().display());
    let mut problems = 0;
    for d in &specs {
        let sink = Sink::open(d, c.timeout);
        let cursor = store.get(&d.name)?;
        let lag = match cursor {
            Some(cur) if cur > highest => {
                problems += 1;
                format!("cursor {} is past the table's last id {}: a restored database? (runbook audit-export.md)", cur, highest)
            }
            Some(cur) => format!("cursor {}, {} id(s) behind", cur, highest - cur),
            None => "new: starts at its `start`".to_string(),
        };
        match sink {
            Ok(_) => println!("  {}: {}", d.describe(), lag),
            Err(e) => {
                problems += 1;
                println!("  {}: CANNOT OPEN: {}", d.describe(), e);
            }
        }
    }
    if problems > 0 {
        return Err(format!("{} problem(s)", problems));
    }
    Ok(())
}
