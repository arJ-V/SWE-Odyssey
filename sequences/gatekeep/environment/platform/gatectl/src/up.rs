//! `gatectl up`, `down`, `status`: the gateway and the development upstreams as background
//! processes of this workstation. Their logs, process ids and the admin token are kept in
//! <repo>/.gatekeep/. A second gateway (a rehearsal, ADR 0011) runs with `--port-offset N` on its
//! own database: proxy 8080+N, admin 9901+N, its files in <repo>/.gatekeep/port-offset-N/; it shares
//! the development upstreams.
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

pub fn run_dir(repo: &Path) -> PathBuf {
    repo.join(".gatekeep")
}

fn gateway_dir(repo: &Path, offset: u16) -> PathBuf {
    if offset == 0 {
        run_dir(repo)
    } else {
        run_dir(repo).join(format!("port-offset-{}", offset))
    }
}

pub fn binary(repo: &Path, name: &str) -> PathBuf {
    let target = std::env::var("CARGO_TARGET_DIR").ok().filter(|v| !v.is_empty()).map(PathBuf::from).unwrap_or_else(|| repo.join("target"));
    match std::env::var("CARGO_BUILD_TARGET").ok().filter(|v| !v.is_empty()) {
        Some(triple) => target.join(triple).join("debug").join(name),
        None => target.join("debug").join(name),
    }
}

/// The sha256 of a built binary, short: what `deploy --rehearse` started.
pub fn build_id(repo: &Path) -> Result<String, String> {
    let exe = binary(repo, "gatekeep");
    let bytes = std::fs::read(&exe).map_err(|e| format!("{}: {}", exe.display(), e))?;
    Ok(crate::model::sha256_hex(&bytes)[..16].to_string())
}

fn pid_in(dir: &Path, name: &str) -> Option<u32> {
    let p: u32 = std::fs::read_to_string(dir.join(format!("{}.pid", name))).ok()?.trim().parse().ok()?;
    Path::new(&format!("/proc/{}", p)).exists().then_some(p)
}

fn spawn(repo: &Path, dir: &Path, name: &str, envs: &[(&str, String)], foreground: bool) -> Result<std::process::Child, String> {
    let exe = binary(repo, name);
    if !exe.is_file() {
        return Err(format!("{} is not built (gatectl deploy --component build)", exe.display()));
    }
    let log = std::fs::File::create(dir.join(format!("{}.log", name))).map_err(|e| e.to_string())?;
    let err = log.try_clone().map_err(|e| e.to_string())?;
    let mut cmd = Command::new(&exe);
    cmd.envs(envs.iter().map(|(k, v)| (*k, v.as_str()))).stdin(Stdio::null()).stdout(log).stderr(err);
    if !foreground {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    let child = cmd.spawn().map_err(|e| format!("{}: {}", exe.display(), e))?;
    std::fs::write(dir.join(format!("{}.pid", name)), child.id().to_string()).map_err(|e| e.to_string())?;
    Ok(child)
}

fn proxy_url(offset: u16) -> String {
    if offset == 0 {
        crate::http::gateway_url()
    } else {
        format!("http://127.0.0.1:{}", 8080 + offset)
    }
}

fn wait_healthy(offset: u16, timeout: Duration) -> bool {
    let started = Instant::now();
    while started.elapsed() < timeout {
        if crate::http::request(&proxy_url(offset), "GET", "/healthz", &[], None).map(|r| r.status == 200).unwrap_or(false) {
            return true;
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    false
}

fn admin_token_file(repo: &Path) -> Result<String, String> {
    if let Some(t) = std::env::var("GK_ADMIN_TOKEN").ok().filter(|v| !v.is_empty()) {
        return Ok(t);
    }
    let path = run_dir(repo).join("admin-token");
    if let Ok(t) = std::fs::read_to_string(&path) {
        if !t.trim().is_empty() {
            return Ok(t.trim().to_string());
        }
    }
    let t = crate::token::random_hex(16)?;
    std::fs::write(&path, &t).map_err(|e| e.to_string())?;
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o600)).map_err(|e| e.to_string())?;
    Ok(t)
}

fn stop(dir: &Path, name: &str) {
    if let Some(p) = pid_in(dir, name) {
        let _ = Command::new("kill").arg(p.to_string()).status();
        let started = Instant::now();
        while Path::new(&format!("/proc/{}", p)).exists() && started.elapsed() < Duration::from_secs(5) {
            std::thread::sleep(Duration::from_millis(100));
        }
        println!("stopped {} ({})", name, p);
    }
    let _ = std::fs::remove_file(dir.join(format!("{}.pid", name)));
}

/// Start the gateway (and the dev upstreams, unless they run). `db`: the database it serves
/// (PGDATABASE otherwise); `offset`: ports and files of a second gateway.
pub fn up(repo: &Path, foreground: bool, restart: bool, db: Option<&str>, offset: u16) -> Result<bool, String> {
    let dir = gateway_dir(repo, offset);
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    if restart {
        stop(&dir, "gatekeep");
        if offset == 0 {
            stop(&dir, "gk-devupstream");
        }
    } else if pid_in(&dir, "gatekeep").is_some() {
        if offset != 0 {
            let started = std::fs::read_to_string(dir.join("build-id")).unwrap_or_default();
            let now = build_id(repo).unwrap_or_default();
            if started.trim() != now {
                return Err(format!(
                    "the gateway on port offset {} runs build {}, not this tree's build {}; `gatectl down --port-offset {}` first, or `gatectl deploy --rehearse`",
                    offset,
                    started.trim(),
                    now,
                    offset
                ));
            }
        }
        println!("gatekeep is already running (gatectl up --restart after a build)");
        return Ok(true);
    }
    let token = admin_token_file(repo)?;
    let clock = std::env::var("GK_CLOCK").unwrap_or_else(|_| "manual".into());
    let start = std::env::var("GK_CLOCK_START").unwrap_or_else(|_| "2026-03-02T09:00:00Z".into());
    let main_dir = run_dir(repo);
    let mut dev = None;
    if pid_in(&main_dir, "gk-devupstream").is_none() {
        let upstream_log = main_dir.join("upstream-requests.jsonl").display().to_string();
        dev = Some(spawn(repo, &main_dir, "gk-devupstream", &[("GK_UPSTREAM_LOG", upstream_log)], foreground)?);
    }
    let mut envs = vec![("GK_ADMIN_TOKEN", token), ("GK_CLOCK", clock), ("GK_CLOCK_START", start)];
    if let Some(d) = db {
        envs.push(("PGDATABASE", d.to_string()));
    }
    if offset != 0 {
        envs.push(("GK_PROXY_ADDR", format!("127.0.0.1:{}", 8080 + offset)));
        envs.push(("GK_ADMIN_ADDR", format!("127.0.0.1:{}", 9901 + offset)));
    }
    let id = build_id(repo)?;
    let mut gw = spawn(repo, &dir, "gatekeep", &envs, foreground)?;
    std::fs::write(dir.join("build-id"), &id).map_err(|e| e.to_string())?;
    if !wait_healthy(offset, Duration::from_secs(15)) {
        return Err(format!("the gateway did not answer /healthz; see {}", dir.join("gatekeep.log").display()));
    }
    println!(
        "gatekeep up (build {}): proxy {}, admin http://127.0.0.1:{}, database {}; logs in {}",
        id,
        proxy_url(offset),
        9901 + offset,
        db.map(str::to_string).or_else(|| std::env::var("PGDATABASE").ok()).unwrap_or_else(|| "gatekeep".into()),
        dir.display()
    );
    if foreground {
        let status = gw.wait().map_err(|e| e.to_string())?;
        if let Some(mut d) = dev {
            let _ = d.kill();
        }
        return Ok(status.success());
    }
    Ok(true)
}

pub fn down(repo: &Path, offset: u16) -> Result<bool, String> {
    let dir = gateway_dir(repo, offset);
    stop(&dir, "gatekeep");
    if offset == 0 {
        stop(&dir, "gk-devupstream");
    }
    Ok(true)
}

pub fn status(repo: &Path) -> Result<bool, String> {
    for name in ["gatekeep", "gk-devupstream"] {
        match pid_in(&run_dir(repo), name) {
            Some(p) => println!("{:16} running ({})", name, p),
            None => println!("{:16} not running", name),
        }
    }
    if let Ok(rd) = std::fs::read_dir(run_dir(repo)) {
        for e in rd.flatten() {
            let n = e.file_name().to_string_lossy().into_owned();
            if let Some(off) = n.strip_prefix("port-offset-") {
                if let Some(p) = pid_in(&e.path(), "gatekeep") {
                    let id = std::fs::read_to_string(e.path().join("build-id")).unwrap_or_default();
                    println!("{:16} running ({}), port offset {}, build {}", "gatekeep", p, off, id.trim());
                }
            }
        }
    }
    match crate::http::admin(repo, "GET", "/admin/snapshot", None).and_then(|r| r.json()) {
        Ok(v) => println!("snapshot         generation {}, {} route(s)", v["generation"], v["routes"]),
        Err(e) => println!("snapshot         unavailable ({})", e),
    }
    match crate::db::connect() {
        Ok(mut db) => match db.query("SELECT name FROM gk.schema_migrations ORDER BY applied_order", &[]) {
            Ok(rows) => println!("migrations       {} applied, last {}", rows.len(), rows.last().map(|r| r.get::<_, String>(0)).unwrap_or_default()),
            Err(e) => println!("migrations       {}", crate::db::err(e)),
        },
        Err(e) => println!("database         {}", e),
    }
    Ok(true)
}
