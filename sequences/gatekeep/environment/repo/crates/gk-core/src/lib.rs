//! gk-core: what every slot and every crate of the gateway shares: the configuration snapshot,
//! request extensions, errors, the house clock, audit entries, access records, metrics and paths.
pub mod access;
pub mod audit;
pub mod body;
pub mod clock;
pub mod config;
pub mod db;
pub mod error;
pub mod ext;
pub mod metrics;
pub mod path;
pub mod snapshot;
