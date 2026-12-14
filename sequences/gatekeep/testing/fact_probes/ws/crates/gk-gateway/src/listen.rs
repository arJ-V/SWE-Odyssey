//! Snapshot rebuilds: at start, on NOTIFY gk_config and on POST /admin/reload.
use gk_core::config::UpstreamDef;
use gk_core::snapshot::{self, Snapshot};
use gk_limits::registry::{self as limits, Limiters};
use gk_policy::reload::{self, CompiledPolicy};
use std::collections::BTreeMap;
use std::sync::Arc;
use tokio::sync::Mutex;

static LOCK: Mutex<()> = Mutex::const_new(());

pub async fn rebuild() -> Result<u64, String> {
    let _g = LOCK.lock().await;
    let client = gk_core::db::connect().await.map_err(|e| e.to_string())?;
    let rows = gk_core::db::load(&client).await.map_err(|e| e.to_string())?;
    let prev = snapshot::current();
    let mut snap = Snapshot::empty();
    snap.generation = prev.generation + 1;
    snap.routes = rows.routes.clone();
    snap.upstreams = rows.upstreams.iter().map(|u: &UpstreamDef| (u.name.clone(), u.clone())).collect::<BTreeMap<_, _>>();
    snap.rows = rows;
    let prev_policy = prev.part::<CompiledPolicy>("policy");
    let policy = reload::rebuild(&snap, prev_policy.as_deref());
    let prev_limits = prev.part::<Limiters>("limits");
    let lim = limits::rebuild(&snap.rows.limits, prev_limits.as_deref());
    snap.parts.insert("policy", Arc::new(policy));
    snap.parts.insert("limits", Arc::new(lim));
    Ok(snapshot::install(snap))
}

pub async fn run_listener() {
    loop {
        let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
        let task = tokio::spawn(gk_core::db::listen(tx));
        while let Some(_payload) = rx.recv().await {
            if let Err(e) = rebuild().await {
                eprintln!("reload failed: {}", e);
            }
        }
        let _ = task.await;
        tokio::time::sleep(std::time::Duration::from_secs(1)).await;
    }
}

pub async fn audit_writer(mut rx: tokio::sync::mpsc::UnboundedReceiver<gk_core::audit::AuditEvent>) {
    let mut buf = Vec::new();
    loop {
        tokio::select! {
            ev = rx.recv() => match ev { Some(e) => buf.push(e), None => break },
            _ = tokio::time::sleep(std::time::Duration::from_millis(200)) => {
                if buf.is_empty() { continue; }
                if let Ok(client) = gk_core::db::connect().await {
                    for e in buf.drain(..) {
                        let _ = gk_core::db::write_audit(&client, &e).await;
                    }
                }
            }
        }
    }
}
