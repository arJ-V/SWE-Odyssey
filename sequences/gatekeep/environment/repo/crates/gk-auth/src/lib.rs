//! gk-auth: credentials (root tokens, API keys, legacy Basic logins) and the principals the auth
//! slot makes of them through the authenticators (ADR 0002).
pub mod apikey;
pub mod authn;
pub mod basic;
pub mod child;
pub mod keys;
pub mod principal;
pub mod token;
pub mod issuer;

pub use authn::{Authenticator, Scheme, AUTHENTICATORS};
pub use principal::Principal;
