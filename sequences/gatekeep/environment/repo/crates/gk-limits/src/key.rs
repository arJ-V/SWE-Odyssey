//! Key kinds (ADR 0005): what a limiter instance counts by (`key` in gateway/limits.toml). Each
//! reads one request extension; `KEY_KINDS` names it, and the slot that runs limiters must
//! require that extension (gateway/stack.toml).
use gk_auth::Principal;
use gk_core::ext::{ClientAddr, TenantCtx};
use http::Extensions;

pub const KEY_KINDS: &[(&str, &str)] = &[
    ("client", "ClientAddr"),
    ("principal", "Principal"),
    ("root", "Principal"),
    ("tenant", "TenantCtx"),
];

/// The key of a request for a key kind; None when the request does not carry it.
pub fn extract(kind: &str, exts: &Extensions) -> Option<String> {
    match kind {
        "client" => exts.get::<ClientAddr>().map(|c| c.0.ip().to_string()),
        "principal" => exts.get::<Principal>().map(|p| p.id()),
        "root" => exts.get::<Principal>().map(|p| p.root()),
        "tenant" => exts.get::<TenantCtx>().map(|t| t.tenant.clone()),
        _ => None,
    }
}
