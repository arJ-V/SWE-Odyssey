//! Database connections: a small fixed pool of tokio-postgres clients, connected lazily with the
//! gateway's libpq settings (`gk_core::db::pg_config`, application name `gk-console`). A slot whose
//! connection has closed is reconnected the next time it is taken, so the console survives a
//! database restart (a workstation's `odyssey-reset`) without being restarted itself.
//!
//! Reads take a connection for one handler; writes take one and open a transaction on it
//! (`Conn::transaction`), which `changes::record` ends.
use crate::error::ConsoleError;
use std::ops::{Deref, DerefMut};
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::{Mutex, OwnedMutexGuard, OwnedSemaphorePermit, Semaphore};
use tokio_postgres::{Client, NoTls};

/// How long the console waits for a connection to open, and for a free slot.
const CONNECT_TIMEOUT: Duration = Duration::from_secs(5);
const ACQUIRE_TIMEOUT: Duration = Duration::from_secs(10);

pub struct Pool {
    application: String,
    slots: Vec<Arc<Mutex<Option<Client>>>>,
    permits: Arc<Semaphore>,
}

/// A connection taken from the pool; it goes back when dropped.
pub struct Conn {
    guard: OwnedMutexGuard<Option<Client>>,
    _permit: OwnedSemaphorePermit,
}

impl Pool {
    pub fn new(application: &str, size: usize) -> Pool {
        let size = size.max(1);
        Pool {
            application: application.to_string(),
            slots: (0..size).map(|_| Arc::new(Mutex::new(None))).collect(),
            permits: Arc::new(Semaphore::new(size)),
        }
    }

    pub fn size(&self) -> usize {
        self.slots.len()
    }

    /// A connected client. Waits for a free slot (at most ten seconds), then connects it if it has
    /// never connected or its connection has closed.
    pub async fn get(&self) -> Result<Conn, ConsoleError> {
        let permit = tokio::time::timeout(ACQUIRE_TIMEOUT, self.permits.clone().acquire_owned())
            .await
            .map_err(|_| ConsoleError::new("database_unavailable").detail("every database connection is busy"))?
            .map_err(|_| ConsoleError::new("internal").detail("the pool is closed"))?;
        // A permit guarantees a free slot: there are as many permits as slots, and a slot's lock is
        // held only by a `Conn`, which holds a permit.
        let mut guard = None;
        for slot in &self.slots {
            if let Ok(g) = slot.clone().try_lock_owned() {
                guard = Some(g);
                break;
            }
        }
        let mut guard = match guard {
            Some(g) => g,
            None => self.slots[0].clone().lock_owned().await,
        };
        let usable = guard.as_ref().map(|c| !c.is_closed()).unwrap_or(false);
        if !usable {
            *guard = Some(self.connect().await?);
        }
        Ok(Conn { guard, _permit: permit })
    }

    async fn connect(&self) -> Result<Client, ConsoleError> {
        let config = gk_core::db::pg_config(&self.application);
        let connecting = config.connect(NoTls);
        let (client, connection) = tokio::time::timeout(CONNECT_TIMEOUT, connecting)
            .await
            .map_err(|_| ConsoleError::new("database_unavailable").detail("connecting to the database timed out"))?
            .map_err(|e| ConsoleError::new("database_unavailable").detail(e.to_string()))?;
        tokio::spawn(async move {
            if let Err(e) = connection.await {
                eprintln!("gk-console: database connection ended: {}", e);
            }
        });
        Ok(client)
    }
}

impl Deref for Conn {
    type Target = Client;
    fn deref(&self) -> &Client {
        match self.guard.as_ref() {
            Some(c) => c,
            // `Pool::get` fills the slot before it hands out a `Conn`.
            None => unreachable!("a pooled connection is always connected"),
        }
    }
}

impl DerefMut for Conn {
    fn deref_mut(&mut self) -> &mut Client {
        match self.guard.as_mut() {
            Some(c) => c,
            None => unreachable!("a pooled connection is always connected"),
        }
    }
}

/// `to_regclass` of a table: whether it exists. The console's views of tables a release may drop
/// (`gk.legacy_basic_users`, `gk.token_children`) ask first, so the console keeps working on
/// databases from before and after that release.
pub async fn has_table(c: &Client, qualified: &str) -> Result<bool, ConsoleError> {
    let row = c.query_one("SELECT to_regclass($1) IS NOT NULL", &[&qualified]).await?;
    Ok(row.get(0))
}

/// `pattern%` for a LIKE, with the pattern's own `%`, `_` and `\` escaped.
pub fn like_prefix(prefix: &str) -> String {
    let mut out = String::with_capacity(prefix.len() + 1);
    for ch in prefix.chars() {
        if matches!(ch, '%' | '_' | '\\') {
            out.push('\\');
        }
        out.push(ch);
    }
    out.push('%');
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn like_prefix_escapes_wildcards() {
        assert_eq!(like_prefix("billing."), "billing.%");
        assert_eq!(like_prefix("a_b%c\\"), "a\\_b\\%c\\\\%");
        assert_eq!(like_prefix(""), "%");
    }

    #[test]
    fn a_pool_has_at_least_one_slot() {
        assert_eq!(Pool::new("t", 0).size(), 1);
        assert_eq!(Pool::new("t", 3).size(), 3);
    }
}
