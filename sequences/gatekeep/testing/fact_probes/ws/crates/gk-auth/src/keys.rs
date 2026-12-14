use gk_core::snapshot::Snapshot;

pub fn tenant_key<'a>(snap: &'a Snapshot, tenant: &str) -> Option<&'a [u8]> {
    snap.rows.token_keys.get(tenant).map(|k| k.as_slice())
}
