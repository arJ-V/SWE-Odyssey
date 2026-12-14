//! gk-audit-export: ships tenants' audit entries (`audit.events`, ADR 0005) to the SIEM each tenant
//! names, under ADR 0013:
//!
//! - an entry is shipped as its `id`, `kind`, `tenant`, `at`, `correlation_id`, `detail` and
//!   `fields`. `internal` is for operators only (ADR 0005) and is never read: the query does not
//!   select it and [`entry::Entry`] has no place for it;
//! - an entry goes only to its own tenant's destinations; entries without a tenant (plan changes,
//!   platform events) go nowhere;
//! - delivery is at least once, in id order per destination: a destination's cursor (the last id
//!   it acknowledged) moves only after its sink accepted the batch, and receivers deduplicate on
//!   `id`;
//! - ids are assigned at insert but become visible at commit, so the export ships only up to the
//!   [`watermark::Watermark`]: the highest id below which every id is either visible or has been
//!   missing long enough to be a rolled-back insert.
//!
//! ```text
//! audit.events --source--> watermark --run::pass--> format (JSON) --sink--> file | http
//!                                         `--> cursor (per destination, a file in the state dir)
//! ```
pub mod config;
pub mod cursor;
pub mod destinations;
pub mod entry;
pub mod format;
pub mod run;
pub mod sink;
pub mod source;
pub mod watermark;
