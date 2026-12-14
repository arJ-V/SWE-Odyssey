//! Database access: runtime queries through tokio-postgres (no compile-time checks), and the
//! gk_config listener.
use crate::config::{BundleRow, ConfigRows, LimitRule, RouteDef, Tenant, UpstreamDef};
use futures_util::{stream, StreamExt};
use tokio::sync::mpsc;
use tokio_postgres::{AsyncMessage, Client, NoTls};

pub async fn connect() -> Result<Client, tokio_postgres::Error> {
    let dsn = std::env::var("GK_DATABASE_URL").unwrap_or_else(|_| "host=127.0.0.1 user=builder dbname=gatekeep".into());
    let (client, conn) = tokio_postgres::connect(&dsn, NoTls).await?;
    tokio::spawn(async move {
        let _ = conn.await;
    });
    Ok(client)
}

/// LISTEN gk_config and forward each notification's payload.
pub async fn listen(tx: mpsc::UnboundedSender<String>) -> Result<(), tokio_postgres::Error> {
    let dsn = std::env::var("GK_DATABASE_URL").unwrap_or_else(|_| "host=127.0.0.1 user=builder dbname=gatekeep".into());
    let (client, mut conn) = tokio_postgres::connect(&dsn, NoTls).await?;
    let mut messages = stream::poll_fn(move |cx| conn.poll_message(cx));
    let pump = tokio::spawn(async move {
        while let Some(msg) = messages.next().await {
            match msg {
                Ok(AsyncMessage::Notification(n)) => {
                    let _ = tx.send(n.payload().to_string());
                }
                Ok(_) => {}
                Err(_) => break,
            }
        }
    });
    client.batch_execute("LISTEN gk_config").await?;
    let _ = pump.await;
    Ok(())
}

pub async fn load(client: &Client) -> Result<ConfigRows, tokio_postgres::Error> {
    let mut rows = ConfigRows::default();
    for r in client.query("SELECT doc::text FROM gk.routes ORDER BY ord", &[]).await? {
        let doc: String = r.get(0);
        if let Ok(def) = serde_json::from_str::<RouteDef>(&doc) {
            rows.routes.push(def);
        }
    }
    for r in client.query("SELECT doc::text FROM gk.upstreams", &[]).await? {
        let doc: String = r.get(0);
        if let Ok(def) = serde_json::from_str::<UpstreamDef>(&doc) {
            rows.upstreams.push(def);
        }
    }
    for r in client.query("SELECT name, kind, key, tiers::text, params::text FROM gk.limit_rules ORDER BY ord", &[]).await? {
        let tiers: String = r.get(3);
        let params: String = r.get(4);
        rows.limits.push(LimitRule {
            name: r.get(0),
            kind: r.get(1),
            key: r.get(2),
            tiers: serde_json::from_str(&tiers).unwrap_or_default(),
            params: serde_json::from_str(&params).unwrap_or(serde_json::Value::Null),
        });
    }
    for r in client.query("SELECT id, plan FROM gk.tenants", &[]).await? {
        let t = Tenant { id: r.get(0), plan: r.get(1) };
        rows.tenants.insert(t.id.clone(), t);
    }
    for r in client.query("SELECT plan, scope FROM gk.plan_scopes", &[]).await? {
        rows.plan_scopes.entry(r.get(0)).or_default().push(r.get(1));
    }
    for r in client.query("SELECT scope FROM gk.scopes", &[]).await? {
        rows.scopes.push(r.get(0));
    }
    for r in client.query("SELECT jti FROM gk.tokens WHERE revoked", &[]).await? {
        rows.revoked.push(r.get(0));
    }
    for r in client.query("SELECT tenant, secret FROM gk.token_keys WHERE active", &[]).await? {
        rows.token_keys.insert(r.get(0), r.get(1));
    }
    for r in client.query("SELECT key_hash, tenant, name, scopes FROM gk.api_keys", &[]).await? {
        rows.api_keys.insert(r.get(0), (r.get(1), r.get(2), r.get(3)));
    }
    for r in client.query("SELECT username, tenant, password_hash, scopes FROM gk.legacy_basic_users", &[]).await? {
        rows.basic_users.insert(r.get(0), (r.get(1), r.get(2), r.get(3)));
    }
    for r in client.query("SELECT layer, name, version, source, sha256 FROM gk.policy_bundles WHERE active", &[]).await? {
        rows.bundles.push(BundleRow { layer: r.get(0), name: r.get(1), version: r.get(2), source: r.get(3), sha256: r.get(4) });
    }
    Ok(rows)
}

pub async fn write_audit(client: &Client, ev: &crate::audit::AuditEvent) -> Result<u64, tokio_postgres::Error> {
    client
        .execute(
            "INSERT INTO audit.events (kind, tenant, correlation_id, at, detail, internal, fields) VALUES ($1, $2, $3, $4::text::timestamptz, $5, $6, $7::text::jsonb)",
            &[&ev.kind, &ev.tenant, &ev.correlation_id, &ev.at, &ev.detail, &ev.internal, &ev.fields.to_string()],
        )
        .await
}
