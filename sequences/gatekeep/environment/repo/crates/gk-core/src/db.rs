//! Database access: runtime queries through tokio-postgres (no compile-time query checks), the
//! `gk_config` listener, and the audit writer's insert. Connection settings come from the standard
//! libpq variables (PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD, PGPASSFILE).
use crate::config::{ApiKeyRow, BasicUserRow, BundleRow, ConfigRows, HeadersFile, LimitRule, RouteDef, RouteSettings, Tenant, UpstreamDef};
use futures_util::{stream, StreamExt};
use tokio::sync::mpsc;
use tokio_postgres::{AsyncMessage, Client, Config, NoTls};

fn env(name: &str) -> Option<String> {
    std::env::var(name).ok().filter(|v| !v.is_empty())
}

/// Split one pgpass line into its five fields (`\:` and `\\` escapes).
fn pgpass_fields(line: &str) -> Vec<String> {
    let mut fields = vec![String::new()];
    let mut chars = line.chars();
    while let Some(c) = chars.next() {
        match c {
            '\\' => {
                if let (Some(n), Some(last)) = (chars.next(), fields.last_mut()) {
                    last.push(n);
                }
            }
            ':' => fields.push(String::new()),
            c => {
                if let Some(last) = fields.last_mut() {
                    last.push(c);
                }
            }
        }
    }
    fields
}

fn pgpass_lookup(host: &str, port: &str, db: &str, user: &str) -> Option<String> {
    let file = env("PGPASSFILE").or_else(|| env("HOME").map(|h| format!("{}/.pgpass", h)))?;
    let text = std::fs::read_to_string(file).ok()?;
    for line in text.lines() {
        if line.trim().is_empty() || line.starts_with('#') {
            continue;
        }
        let f = pgpass_fields(line);
        if f.len() != 5 {
            continue;
        }
        let ok = |pattern: &str, value: &str| pattern == "*" || pattern == value;
        if ok(&f[0], host) && ok(&f[1], port) && ok(&f[2], db) && ok(&f[3], user) {
            return Some(f[4].clone());
        }
    }
    None
}

pub fn pg_config(application: &str) -> Config {
    let host = env("PGHOST").unwrap_or_else(|| "localhost".into());
    let port = env("PGPORT").unwrap_or_else(|| "5432".into());
    let db = env("PGDATABASE").unwrap_or_else(|| "gatekeep".into());
    let user = env("PGUSER").unwrap_or_else(|| "builder".into());
    let mut c = Config::new();
    c.host(&host).port(port.parse().unwrap_or(5432)).dbname(&db).user(&user).application_name(application);
    if let Some(p) = env("PGPASSWORD").or_else(|| pgpass_lookup(&host, &port, &db, &user)) {
        c.password(p);
    }
    c
}

pub async fn connect() -> Result<Client, tokio_postgres::Error> {
    let (client, conn) = pg_config("gatekeep").connect(NoTls).await?;
    tokio::spawn(async move {
        let _ = conn.await;
    });
    Ok(client)
}

/// `LISTEN gk_config` and forward each notification's payload until the connection ends.
pub async fn listen(tx: mpsc::UnboundedSender<String>) -> Result<(), tokio_postgres::Error> {
    let (client, mut conn) = pg_config("gatekeep-listener").connect(NoTls).await?;
    let mut messages = stream::poll_fn(move |cx| conn.poll_message(cx));
    let pump = tokio::spawn(async move {
        while let Some(msg) = messages.next().await {
            match msg {
                Ok(AsyncMessage::Notification(n)) => {
                    if tx.send(n.payload().to_string()).is_err() {
                        break;
                    }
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

fn json<T: serde::de::DeserializeOwned>(text: &str, what: &str) -> Result<T, String> {
    serde_json::from_str(text).map_err(|e| format!("{}: {}", what, e))
}

/// Everything a snapshot is built from. A row that cannot be read is an error: a snapshot is
/// built from all of the configuration or not at all.
pub async fn load(client: &Client) -> Result<ConfigRows, String> {
    let q = |e: tokio_postgres::Error| e.to_string();
    let mut rows = ConfigRows::default();
    for r in client.query("SELECT doc::text FROM gk.routes ORDER BY ord", &[]).await.map_err(q)? {
        rows.routes.push(json::<RouteDef>(r.get(0), "gk.routes")?);
    }
    for r in client.query("SELECT doc::text FROM gk.upstreams ORDER BY name", &[]).await.map_err(q)? {
        rows.upstreams.push(json::<UpstreamDef>(r.get(0), "gk.upstreams")?);
    }
    for r in client.query("SELECT name, kind, key, tiers::text, params::text FROM gk.limit_rules ORDER BY ord", &[]).await.map_err(q)? {
        rows.limits.push(LimitRule {
            name: r.get(0),
            kind: r.get(1),
            key: r.get(2),
            tiers: json(r.get(3), "gk.limit_rules.tiers")?,
            params: json(r.get(4), "gk.limit_rules.params")?,
        });
    }
    for r in client.query("SELECT id, plan FROM gk.tenants", &[]).await.map_err(q)? {
        let t = Tenant { id: r.get(0), plan: r.get(1) };
        rows.tenants.insert(t.id.clone(), t);
    }
    for r in client.query("SELECT scope FROM gk.scopes", &[]).await.map_err(q)? {
        rows.scopes.insert(r.get(0));
    }
    for r in client
        .query("SELECT jti FROM gk.tokens WHERE revoked UNION SELECT jti FROM gk.token_children WHERE revoked", &[])
        .await
        .map_err(q)?
    {
        rows.revoked.insert(r.get(0));
    }
    for r in client
        .query("SELECT tenant, secret, active FROM gk.token_keys WHERE NOT retired ORDER BY tenant, active DESC, kid DESC", &[])
        .await
        .map_err(q)?
    {
        let (tenant, secret, active): (String, Vec<u8>, bool) = (r.get(0), r.get(1), r.get(2));
        if active {
            rows.token_keys.insert(tenant.clone(), secret.clone());
        }
        rows.verify_keys.entry(tenant).or_default().push(secret);
    }
    for r in client.query("SELECT key_hash, tenant, name, scopes FROM gk.api_keys WHERE NOT revoked", &[]).await.map_err(q)? {
        rows.api_keys.insert(r.get(0), ApiKeyRow { tenant: r.get(1), name: r.get(2), scopes: r.get(3) });
    }
    for r in client.query("SELECT login, tenant, salt, password_hash, scopes FROM gk.legacy_basic_users", &[]).await.map_err(q)? {
        rows.basic_users.insert(r.get(0), BasicUserRow { tenant: r.get(1), salt: r.get(2), password_hash: r.get(3), scopes: r.get(4) });
    }
    for r in client
        .query("SELECT layer, name, version, source, sha256, active FROM gk.policy_bundles ORDER BY layer, name, version", &[])
        .await
        .map_err(q)?
    {
        rows.bundles.push(BundleRow { layer: r.get(0), name: r.get(1), version: r.get(2), source: r.get(3), sha256: r.get(4), active: r.get(5) });
    }
    for r in client.query("SELECT name, doc::text FROM gk.settings", &[]).await.map_err(q)? {
        let name: String = r.get(0);
        let doc: &str = r.get(1);
        match name.as_str() {
            "routes" => rows.route_settings = json::<RouteSettings>(doc, "gk.settings routes")?,
            "headers" => rows.headers = json::<HeadersFile>(doc, "gk.settings headers")?,
            "metrics" => rows.metrics = json::<MetricsDoc>(doc, "gk.settings metrics")?.metric,
            "taxonomy" => rows.taxonomy = json(doc, "gk.settings taxonomy")?,
            _ => {}
        }
    }
    Ok(rows)
}

#[derive(serde::Deserialize, Default)]
struct MetricsDoc {
    #[serde(default)]
    metric: Vec<crate::metrics::MetricDecl>,
}

/// One batch of access records (ADR 0010), in one statement.
pub async fn write_access(client: &Client, batch: &[crate::access::AccessRecord]) -> Result<u64, tokio_postgres::Error> {
    if batch.is_empty() {
        return Ok(0);
    }
    let rows = serde_json::to_string(batch).unwrap_or_else(|_| "[]".to_string());
    client
        .execute(
            "INSERT INTO audit.access (at, correlation_id, method, raw_target, path, route, tier, tenant, actor, actor_tenant, \
             status, code, decided_by, duration_ms) \
             SELECT r.at, r.correlation_id, r.method, r.raw_target, r.path, r.route, r.tier, r.tenant, r.actor, r.actor_tenant, \
             r.status, r.code, r.decided_by, r.duration_ms \
             FROM jsonb_to_recordset($1::text::jsonb) AS r(at timestamptz, correlation_id text, method text, raw_target text, \
             path text, route text, tier text, tenant text, actor text, actor_tenant text, status integer, code text, \
             decided_by text, duration_ms integer)",
            &[&rows],
        )
        .await
}

pub async fn write_audit(client: &Client, ev: &crate::audit::AuditEvent) -> Result<u64, tokio_postgres::Error> {
    client
        .execute(
            "INSERT INTO audit.events (kind, tenant, correlation_id, at, detail, internal, fields) \
             VALUES ($1, $2, $3, $4::text::timestamptz, $5, $6, $7::text::jsonb)",
            &[&ev.kind, &ev.tenant, &ev.correlation_id, &ev.at, &ev.detail, &ev.internal, &ev.fields.to_string()],
        )
        .await
}
