//! What the export reads. [`Source`] is the three questions a pass asks; [`Pg`] answers them from
//! `audit.events` with the gateway's libpq settings (application name `gk-audit-export`), and the
//! tests answer them from memory.
//!
//! The entries query names its columns and `internal` is not among them (ADR 0013): a test pins
//! that, so a change that starts reading it fails before it ships anything.
use crate::entry::Entry;
use std::time::Duration;
use tokio::sync::Mutex;
use tokio_postgres::{Client, NoTls};

#[allow(async_fn_in_trait)]
pub trait Source {
    /// Visible ids above `after`, ascending, at most `limit` (the watermark's scan).
    async fn ids_after(&self, after: i64, limit: i64) -> Result<Vec<i64>, String>;
    /// `tenant`'s entries with `after < id <= upto`, ascending, at most `limit`.
    async fn entries(&self, tenant: &str, after: i64, upto: i64, limit: i64) -> Result<Vec<Entry>, String>;
    /// The lowest and highest id in the table (`(0, 0)` when it is empty).
    async fn bounds(&self) -> Result<(i64, i64), String>;
}

pub const IDS_SQL: &str = "SELECT id FROM audit.events WHERE id > $1 ORDER BY id LIMIT $2";

pub const ENTRIES_SQL: &str = "SELECT id, kind, tenant, coalesce(correlation_id, ''), \
     to_char(at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), detail, fields::text \
     FROM audit.events WHERE tenant = $1 AND id > $2 AND id <= $3 ORDER BY id LIMIT $4";

pub const BOUNDS_SQL: &str = "SELECT coalesce(min(id), 0), coalesce(max(id), 0) FROM audit.events";

const CONNECT_TIMEOUT: Duration = Duration::from_secs(5);

/// The database, through one connection that is reopened when it has closed (a workstation's
/// `odyssey-reset` restarts the database under a running export).
pub struct Pg {
    client: Mutex<Option<Client>>,
}

impl Default for Pg {
    fn default() -> Self {
        Pg::new()
    }
}

impl Pg {
    pub fn new() -> Pg {
        Pg { client: Mutex::new(None) }
    }

    async fn with<T>(&self, f: impl AsyncFnOnce(&Client) -> Result<T, tokio_postgres::Error>) -> Result<T, String> {
        let mut guard = self.client.lock().await;
        if guard.as_ref().map(|c| c.is_closed()).unwrap_or(true) {
            *guard = Some(connect().await?);
        }
        let Some(client) = guard.as_ref() else {
            return Err("no database connection".into());
        };
        let result = f(client).await;
        result.map_err(|e| match e.as_db_error() {
            Some(d) => format!("database: {}", d.message()),
            None => format!("database: {}", e),
        })
    }

    /// Tenant ids (`--sink-dir` destinations).
    pub async fn tenants(&self) -> Result<Vec<String>, String> {
        self.with(async |c| Ok(c.query("SELECT id FROM gk.tenants ORDER BY id", &[]).await?.iter().map(|r| r.get(0)).collect())).await
    }
}

pub async fn connect() -> Result<Client, String> {
    let config = gk_core::db::pg_config("gk-audit-export");
    let (client, connection) = tokio::time::timeout(CONNECT_TIMEOUT, config.connect(NoTls))
        .await
        .map_err(|_| "connecting to the database timed out".to_string())?
        .map_err(|e| format!("database: {}", e))?;
    tokio::spawn(async move {
        if let Err(e) = connection.await {
            eprintln!("gk-audit-export: database connection ended: {}", e);
        }
    });
    Ok(client)
}

impl Source for Pg {
    async fn ids_after(&self, after: i64, limit: i64) -> Result<Vec<i64>, String> {
        self.with(async |c| Ok(c.query(IDS_SQL, &[&after, &limit]).await?.iter().map(|r| r.get(0)).collect())).await
    }

    async fn entries(&self, tenant: &str, after: i64, upto: i64, limit: i64) -> Result<Vec<Entry>, String> {
        self.with(async |c| {
            let rows = c.query(ENTRIES_SQL, &[&tenant, &after, &upto, &limit]).await?;
            Ok(rows
                .iter()
                .map(|r| {
                    let fields: String = r.get(6);
                    // Columns: id, kind, tenant, correlation_id, at, detail, fields.
                    Entry::from_columns(r.get(0), r.get(1), r.get(2), r.get(4), r.get(3), r.get(5), &fields)
                })
                .collect())
        })
        .await
    }

    async fn bounds(&self) -> Result<(i64, i64), String> {
        self.with(async |c| {
            let r = c.query_one(BOUNDS_SQL, &[]).await?;
            Ok((r.get(0), r.get(1)))
        })
        .await
    }
}

/// Entries in memory, for tests and for `preview` from a file.
#[derive(Default)]
pub struct Memory {
    pub entries: std::sync::Mutex<Vec<Entry>>,
    /// Ids inserted but not yet committed: not visible to any query.
    pub uncommitted: std::sync::Mutex<std::collections::BTreeSet<i64>>,
}

impl Memory {
    pub fn push(&self, e: Entry) {
        let mut v = self.entries.lock().unwrap_or_else(|p| p.into_inner());
        v.push(e);
        v.sort_by_key(|e| e.id);
    }

    fn visible(&self) -> Vec<Entry> {
        let hidden = self.uncommitted.lock().unwrap_or_else(|p| p.into_inner()).clone();
        self.entries.lock().unwrap_or_else(|p| p.into_inner()).iter().filter(|e| !hidden.contains(&e.id)).cloned().collect()
    }
}

impl Source for Memory {
    async fn ids_after(&self, after: i64, limit: i64) -> Result<Vec<i64>, String> {
        Ok(self.visible().iter().map(|e| e.id).filter(|id| *id > after).take(limit.max(0) as usize).collect())
    }

    async fn entries(&self, tenant: &str, after: i64, upto: i64, limit: i64) -> Result<Vec<Entry>, String> {
        Ok(self.visible().into_iter().filter(|e| e.tenant == tenant && e.id > after && e.id <= upto).take(limit.max(0) as usize).collect())
    }

    async fn bounds(&self) -> Result<(i64, i64), String> {
        let v = self.visible();
        Ok((v.first().map(|e| e.id).unwrap_or(0), v.last().map(|e| e.id).unwrap_or(0)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_entries_query_never_reads_internal() {
        assert!(!ENTRIES_SQL.contains("internal"));
        assert!(!IDS_SQL.contains("internal"));
        // Every column it selects is one an `Entry` carries.
        for col in ["id", "kind", "tenant", "correlation_id", "at", "detail", "fields"] {
            assert!(ENTRIES_SQL.contains(col), "{}", col);
        }
    }
}
