//! Token keys (gk.token_keys, ADR 0002): each tenant has one active key, which signs new root
//! tokens; a key rotated out keeps verifying the tokens it signed until it is retired.
use gk_core::snapshot::Snapshot;

/// The tenant's active key: what signs a token issued now.
pub fn tenant_key<'a>(snap: &'a Snapshot, tenant: &str) -> Option<&'a [u8]> {
    snap.rows.token_keys.get(tenant).map(|k| k.as_slice()).filter(|k| !k.is_empty())
}

/// Every key that verifies the tenant's tokens, the active one first.
pub fn verify_keys<'a>(snap: &'a Snapshot, tenant: &str) -> impl Iterator<Item = &'a [u8]> {
    snap.rows.verify_keys.get(tenant).into_iter().flatten().map(|k| k.as_slice()).filter(|k| !k.is_empty())
}
