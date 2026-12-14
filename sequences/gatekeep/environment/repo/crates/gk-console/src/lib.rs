//! gk-console: the operations console (docs/console/README.md, ADR 0011).
//!
//! An HTTP service on `127.0.0.1:9902` (`GK_CONSOLE_ADDR`) that account management, billing,
//! support and the platform team use to read and change production data that is not code: tenants
//! and their plans, the scopes each plan grants, issued credentials and their revocation, and tenant
//! settings. It also shows which policy bundle versions are in force and where each came from.
//!
//! It serves a JSON API under `/api/v1/` (docs/console/api.md) and HTML pages under `/ui/` for the
//! same operations. Every write runs in one transaction that ends in `changes::record`: an entry in
//! `audit.events` (kind `console`) and `NOTIFY gk_config`, which Postgres delivers at commit, so the
//! running gateway rebuilds its snapshot from the committed rows (ADR 0001).
//!
//! The console reads and writes the database only; it links no gateway crate but `gk-core` (the
//! house clock and the database settings) and never runs inside the gateway's process.
pub mod changes;
pub mod chains;
pub mod clock;
pub mod config;
pub mod credentials;
pub mod db;
pub mod error;
pub mod gateway;
pub mod ids;
pub mod model;
pub mod operators;
pub mod plans;
pub mod policies;
pub mod random;
pub mod repo;
pub mod settings;
pub mod tenants;
pub mod web;

use std::sync::Arc;

/// Everything a request handler needs: configuration, the database pool, the operator registry
/// and the gateway's admin client. Shared by every handler as `State<Arc<App>>`.
pub struct App {
    pub config: config::Config,
    pub pool: db::Pool,
    pub operators: operators::Registry,
    pub gateway: gateway::Gateway,
    pub sessions: web::session::Sessions,
}

impl App {
    pub fn new(config: config::Config, operators: operators::Registry) -> Arc<App> {
        let pool = db::Pool::new("gk-console", config.pool_size);
        let gateway = gateway::Gateway::new(&config.gateway_admin, config.admin_token_file(), config.gateway_timeout);
        let sessions = web::session::Sessions::new(config.session_ttl_s);
        Arc::new(App { config, pool, operators, gateway, sessions })
    }

    /// Business time now, in Unix seconds (ADR 0007): the running gateway's clock when it answers,
    /// so that a console write on a workstation with a manual clock is stamped with the same time
    /// the gateway uses; otherwise the console's own house clock.
    pub async fn business_now(&self) -> i64 {
        clock::business_now(&self.gateway).await
    }

    /// Refuse a write when the console was started read-only (`GK_CONSOLE_READ_ONLY=1`).
    pub fn writable(&self) -> Result<(), error::ConsoleError> {
        if self.config.read_only {
            return Err(error::ConsoleError::new("read_only").detail(format!(
                "this console was started read-only against database {}",
                self.config.database
            )));
        }
        Ok(())
    }
}
