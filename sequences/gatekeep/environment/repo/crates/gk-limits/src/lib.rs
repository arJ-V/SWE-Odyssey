//! gk-limits: the limiter registry (ADR 0005), key kinds and the limiter kinds.
pub mod admin_window;
pub mod key;
pub mod registry;
pub mod state;

pub use registry::{Admission, Grant, Limiter, Refusal};
