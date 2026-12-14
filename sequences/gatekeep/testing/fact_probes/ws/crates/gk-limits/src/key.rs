//! Key kinds: each reads one extension.
use gk_auth::Principal;
use gk_core::ext::{ClientAddr, TenantCtx};

pub const KEY_KINDS: &[(&str, &str)] = &[("client", "ClientAddr"), ("principal", "Principal"), ("root", "Principal"), ("tenant", "TenantCtx")];

pub struct KeyInputs<'a> {
    pub client: Option<&'a ClientAddr>,
    pub principal: Option<&'a Principal>,
    pub tenant: Option<&'a TenantCtx>,
}

pub fn key_for(kind: &str, inputs: &KeyInputs<'_>) -> Option<String> {
    match kind {
        "client" => inputs.client.map(|c| c.0.ip().to_string()),
        "principal" => inputs.principal.map(|p| p.label()),
        "root" => inputs.principal.map(|p| p.root()),
        "tenant" => inputs.tenant.map(|t| t.tenant.clone()),
        _ => None,
    }
}
