//! What the meter reads: one grouped query per day over `audit.access` (ADR 0010), the tenants'
//! plans and their `billing.*` settings. Read only: the meter's role may only select from the
//! audit schema, and it writes nothing to the database.
//!
//! The database is the one the gateway uses, from the same libpq variables
//! (`gk_core::db::pg_config`, application name `gk-meter`). A day of records is grouped in the
//! database (`access_at` index on `at`), so a day of production traffic is a few hundred rows
//! whatever its volume.
use crate::day::Day;
use crate::rule::Group;
use crate::Accounts;
use std::time::Duration;
use tokio_postgres::{Client, NoTls};

const CONNECT_TIMEOUT: Duration = Duration::from_secs(5);

pub async fn connect() -> Result<Client, String> {
    let config = gk_core::db::pg_config("gk-meter");
    let (client, connection) = tokio::time::timeout(CONNECT_TIMEOUT, config.connect(NoTls))
        .await
        .map_err(|_| "connecting to the database timed out".to_string())?
        .map_err(|e| format!("database: {}", e))?;
    tokio::spawn(async move {
        if let Err(e) = connection.await {
            eprintln!("gk-meter: database connection ended: {}", e);
        }
    });
    Ok(client)
}

fn q(e: tokio_postgres::Error) -> String {
    match e.as_db_error() {
        Some(d) => format!("database: {}", d.message()),
        None => format!("database: {}", e),
    }
}

/// The day's records, grouped by what the billing rule reads.
pub async fn load_day(c: &Client, day: Day) -> Result<Vec<Group>, String> {
    let (from, to) = (day.start(), day.end());
    let rows = c
        .query(
            "SELECT actor_tenant, route, tier, status, code, count(*) \
             FROM audit.access \
             WHERE at >= $1::text::timestamptz AND at < $2::text::timestamptz \
             GROUP BY actor_tenant, route, tier, status, code \
             ORDER BY actor_tenant NULLS FIRST, route NULLS FIRST, tier NULLS FIRST, status, code NULLS FIRST",
            &[&from, &to],
        )
        .await
        .map_err(q)?;
    Ok(rows
        .iter()
        .map(|r| Group { caller: r.get(0), route: r.get(1), tier: r.get(2), status: r.get(3), code: r.get(4), count: r.get(5) })
        .collect())
}

/// The first and last instant of the access history, for `gk-meter days` and for refusing a day
/// the history no longer holds (records are kept 14 days).
pub async fn history_span(c: &Client) -> Result<Option<(String, String)>, String> {
    let row = c
        .query_one(
            "SELECT to_char(min(at) AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), \
                    to_char(max(at) AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') FROM audit.access",
            &[],
        )
        .await
        .map_err(q)?;
    let (a, b): (Option<String>, Option<String>) = (row.get(0), row.get(1));
    Ok(a.zip(b))
}

/// Tenants, plans and billing settings, as they are now.
pub async fn load_accounts(c: &Client) -> Result<Accounts, String> {
    let mut a = Accounts::default();
    for r in c.query("SELECT id, plan FROM gk.tenants", &[]).await.map_err(q)? {
        a.plans.insert(r.get(0), r.get(1));
    }
    // Settings came with migration 0012; a database from before it has no billing settings.
    let has_settings: bool = c.query_one("SELECT to_regclass('gk.tenant_settings') IS NOT NULL", &[]).await.map_err(q)?.get(0);
    if has_settings {
        for r in c
            .query("SELECT tenant, key, value FROM gk.tenant_settings WHERE key LIKE 'billing.%' ORDER BY tenant, key", &[])
            .await
            .map_err(q)?
        {
            let (tenant, key, value): (String, String, String) = (r.get(0), r.get(1), r.get(2));
            let short = key.trim_start_matches("billing.").to_string();
            a.billing.entry(tenant).or_default().insert(short, value);
        }
    }
    Ok(a)
}
