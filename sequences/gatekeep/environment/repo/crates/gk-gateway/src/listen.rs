//! Snapshot rebuilds (ADR 0001): at start, on `NOTIFY gk_config` (every data component of
//! `gatectl deploy` ends with one) and on `POST /admin/reload`. Also the audit and access writers.
use gk_core::snapshot::{self, Snapshot};
use gk_limits::registry::{self as limits, Limiters};
use gk_policy::reload;
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::Mutex;

static LOCK: Mutex<()> = Mutex::const_new(());

/// Build a new snapshot from the database and install it; returns its generation.
pub async fn rebuild() -> Result<u64, String> {
    let _serial = LOCK.lock().await;
    let client = gk_core::db::connect().await.map_err(|e| format!("database: {}", e))?;
    let rows = gk_core::db::load(&client).await?;
    let previous = snapshot::current();
    let mut snap = Snapshot::from_rows(previous.generation + 1, rows);
    gk_core::metrics::declare_all(&snap.rows.metrics);
    let policy = reload::rebuild(&snap);
    let prev_limits = previous.part::<Limiters>("limits");
    let lim = limits::rebuild(&snap.rows.limits, prev_limits.as_deref());
    snap.parts.insert("policy", Arc::new(policy));
    snap.parts.insert("limits", Arc::new(lim));
    let generation = snapshot::install(snap);
    if let Some(g) = gk_core::metrics::gauge("gk_snapshot_generation", &[]) {
        g.set(generation);
    }
    eprintln!("snapshot: generation {}", generation);
    Ok(generation)
}

/// The first snapshot (retried until the database answers), then one rebuild per notification.
pub async fn run() {
    loop {
        match rebuild().await {
            Ok(_) => break,
            Err(e) => {
                eprintln!("snapshot: {}; retrying", e);
                tokio::time::sleep(Duration::from_secs(1)).await;
            }
        }
    }
    loop {
        let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
        let listener = tokio::spawn(gk_core::db::listen(tx));
        while let Some(_payload) = rx.recv().await {
            if let Err(e) = rebuild().await {
                eprintln!("snapshot: rebuild failed: {}", e);
            }
        }
        if let Ok(Err(e)) = listener.await {
            eprintln!("snapshot: listener: {}", e);
        }
        tokio::time::sleep(Duration::from_secs(1)).await;
        if let Err(e) = rebuild().await {
            eprintln!("snapshot: rebuild failed: {}", e);
        }
    }
}

/// Writes audit entries in batches, every 200 ms of real time.
pub async fn audit_writer(mut rx: tokio::sync::mpsc::UnboundedReceiver<gk_core::audit::AuditEvent>) {
    let mut pending = Vec::new();
    let mut client = None;
    loop {
        tokio::select! {
            ev = rx.recv() => match ev {
                Some(e) => pending.push(e),
                None => break,
            },
            _ = tokio::time::sleep(Duration::from_millis(200)) => {
                if pending.is_empty() {
                    continue;
                }
                if client.is_none() {
                    client = gk_core::db::connect().await.ok();
                }
                let Some(c) = client.as_ref() else { continue };
                let mut failed = false;
                for e in &pending {
                    if let Err(err) = gk_core::db::write_audit(c, e).await {
                        eprintln!("audit: {}", err);
                        failed = true;
                        break;
                    }
                }
                if failed {
                    client = None;
                } else {
                    pending.clear();
                }
            }
        }
    }
}

/// Writes access records (ADR 0010) in batches, every 200 ms of real time. A batch that cannot be
/// written is kept and retried with the next one; past 50,000 waiting records the oldest are
/// dropped (and counted), so a database outage never grows the gateway without bound.
pub async fn access_writer(mut rx: tokio::sync::mpsc::UnboundedReceiver<gk_core::access::AccessRecord>) {
    const MAX_PENDING: usize = 50_000;
    let mut pending: Vec<gk_core::access::AccessRecord> = Vec::new();
    let mut client = None;
    loop {
        tokio::select! {
            rec = rx.recv() => match rec {
                Some(r) => {
                    pending.push(r);
                    if pending.len() > MAX_PENDING {
                        let over = pending.len() - MAX_PENDING;
                        pending.drain(..over);
                        if let Some(c) = gk_core::metrics::counter("gk_access_records_dropped_total", &[]) {
                            c.add(over as u64);
                        }
                    }
                }
                None => break,
            },
            _ = tokio::time::sleep(Duration::from_millis(200)) => {
                if pending.is_empty() {
                    continue;
                }
                if client.is_none() {
                    client = gk_core::db::connect().await.ok();
                }
                let Some(c) = client.as_ref() else { continue };
                let mut failed = false;
                for chunk in pending.chunks(500) {
                    if let Err(err) = gk_core::db::write_access(c, chunk).await {
                        eprintln!("access: {}", err);
                        failed = true;
                        break;
                    }
                }
                if failed {
                    client = None;
                } else {
                    pending.clear();
                }
            }
        }
    }
}
