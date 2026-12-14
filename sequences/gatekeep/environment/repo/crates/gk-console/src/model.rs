//! Rows of the `gk` tables as the console shows them (db/migrations/ defines the tables). Secrets
//! never leave the database through these: an API key is shown by its name and the first twelve
//! digits of its hash, a token key by its id and state, never its secret.
use serde::Serialize;

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct TenantRow {
    pub id: String,
    pub name: String,
    pub plan: String,
}

/// A tenant in the tenant list, with what it holds.
#[derive(Debug, Clone, Serialize)]
pub struct TenantSummary {
    #[serde(flatten)]
    pub tenant: TenantRow,
    pub live_tokens: i64,
    pub live_api_keys: i64,
    pub settings: i64,
}

/// The state of a token key (ADR 0002, "Keys"; migration 0010).
#[derive(Debug, Clone, Copy, Serialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum KeyState {
    /// Signs new root tokens and verifies.
    Active,
    /// Rotated out: verifies the tokens it signed, signs nothing.
    VerifyOnly,
    /// Verifies nothing.
    Retired,
}

impl KeyState {
    pub fn of(active: bool, retired: bool) -> KeyState {
        if retired {
            KeyState::Retired
        } else if active {
            KeyState::Active
        } else {
            KeyState::VerifyOnly
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            KeyState::Active => "active",
            KeyState::VerifyOnly => "verify-only",
            KeyState::Retired => "retired",
        }
    }

    pub fn verifies(self) -> bool {
        !matches!(self, KeyState::Retired)
    }
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct TokenKeyRow {
    pub kid: String,
    pub state: KeyState,
}

/// An issued root token (gk.tokens).
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct TokenRow {
    pub jti: String,
    pub tenant: String,
    pub sub: String,
    pub scopes: Vec<String>,
    pub issued_at: i64,
    pub exp: i64,
    pub revoked: bool,
}

/// A child minted by the child endpoint (gk.token_children).
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct ChildRow {
    pub jti: String,
    pub parent_jti: String,
    pub tenant: String,
    pub scopes: Vec<String>,
    pub path_prefix: Option<String>,
    pub label: Option<String>,
    pub exp: i64,
    pub revoked: bool,
}

/// An API key (gk.api_keys), without its hash beyond a short prefix.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct ApiKeyRow {
    pub tenant: String,
    pub name: String,
    pub scopes: Vec<String>,
    pub revoked: bool,
    /// The first twelve hex digits of the key's SHA-256: enough to tell two keys of one name apart.
    pub hash_prefix: String,
}

impl ApiKeyRow {
    pub fn identity(&self) -> String {
        format!("key:{}/{}", self.tenant, self.name)
    }
}

/// A legacy Basic login (gk.legacy_basic_users), without its salt or hash.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct BasicLoginRow {
    pub login: String,
    pub tenant: String,
    pub scopes: Vec<String>,
    pub contact: String,
}

/// One tenant setting (gk.tenant_settings, migration 0012).
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct SettingRow {
    pub tenant: String,
    pub key: String,
    pub value: String,
    pub updated_at: i64,
    pub updated_by: String,
}

/// One version of a policy bundle as deployed or pushed (gk.policy_bundles, migrations 0007, 0011).
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct BundleVersionRow {
    pub layer: String,
    pub name: String,
    pub version: i32,
    pub sha256: String,
    pub active: bool,
    pub origin: String,
    pub activated_at: Option<i64>,
    pub activated_by: String,
}

impl BundleVersionRow {
    pub fn bundle(&self) -> String {
        format!("{}/{}", self.layer, self.name)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn key_states() {
        assert_eq!(KeyState::of(true, false), KeyState::Active);
        assert_eq!(KeyState::of(false, false), KeyState::VerifyOnly);
        assert_eq!(KeyState::of(false, true), KeyState::Retired);
        assert!(KeyState::VerifyOnly.verifies());
        assert!(!KeyState::Retired.verifies());
        assert_eq!(serde_json::to_value(KeyState::VerifyOnly).unwrap(), "verify-only");
    }

    #[test]
    fn api_key_identity_is_the_principal_label() {
        let k = ApiKeyRow { tenant: "t-devco".into(), name: "sync".into(), scopes: vec![], revoked: false, hash_prefix: "0123456789ab".into() };
        assert_eq!(k.identity(), "key:t-devco/sync");
    }

    #[test]
    fn tenant_summary_flattens() {
        let s = TenantSummary {
            tenant: TenantRow { id: "t-devco".into(), name: "Dev Co".into(), plan: "growth".into() },
            live_tokens: 2,
            live_api_keys: 1,
            settings: 0,
        };
        let v = serde_json::to_value(&s).unwrap();
        assert_eq!(v["id"], "t-devco");
        assert_eq!(v["live_tokens"], 2);
    }
}
