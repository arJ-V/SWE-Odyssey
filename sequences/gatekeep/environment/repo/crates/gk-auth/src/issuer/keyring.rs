//! A tenant's token keys (`gk.token_keys`; ADR 0002 "Keys", ADR 0014) as the issuer reads them at
//! the moment of issue. A key is in one of three states, from the row's two flags:
//!
//! | State | `active` | `retired` | Signs new root tokens | Verifies root tokens |
//! |---|---|---|---|---|
//! | active | true | false | yes | yes |
//! | verify-only | false | false | no | yes |
//! | retired | false | true | no | no |
//!
//! A tenant has at most one active key (the unique index `token_keys_one_active`) and an active key
//! is never retired (the check `token_keys_active_not_retired`). Rotation makes a new key active and
//! the one it replaces verify-only; retirement ends a verify-only key. A token does not name its
//! key: the gateway tries every key that verifies, the active one first (`keys::verify_keys`, which
//! the snapshot loads in the order `verify_set` gives).
//!
//! Everything derived from a root token (the children of ADR 0002) stands on the root's signature,
//! never on which key is active today: a root signed under a key that is now verify-only keeps
//! working, and so does every child made from it, until that key is retired.
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use base64::Engine;
use gk_core::error::AppError;
use hmac::{Hmac, Mac};
use sha2::Sha256;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum KeyState {
    Active,
    VerifyOnly,
    Retired,
}

impl KeyState {
    /// The state a row's flags describe; `active` and `retired` together is not a state.
    pub fn of(active: bool, retired: bool) -> Result<KeyState, String> {
        match (active, retired) {
            (true, false) => Ok(KeyState::Active),
            (false, false) => Ok(KeyState::VerifyOnly),
            (false, true) => Ok(KeyState::Retired),
            (true, true) => Err("active and retired at once".into()),
        }
    }

    /// As `gatectl credentials show` prints it.
    pub fn as_str(&self) -> &'static str {
        match self {
            KeyState::Active => "active",
            KeyState::VerifyOnly => "verify-only",
            KeyState::Retired => "retired",
        }
    }

    pub fn signs(&self) -> bool {
        *self == KeyState::Active
    }

    pub fn verifies(&self) -> bool {
        *self != KeyState::Retired
    }

    /// The row's flags (`active`, `retired`) for this state.
    pub fn flags(&self) -> (bool, bool) {
        match self {
            KeyState::Active => (true, false),
            KeyState::VerifyOnly => (false, false),
            KeyState::Retired => (false, true),
        }
    }
}

/// One row of `gk.token_keys`.
#[derive(Clone, PartialEq, Eq)]
pub struct TokenKey {
    pub kid: String,
    pub secret: Vec<u8>,
    pub state: KeyState,
}

impl std::fmt::Debug for TokenKey {
    /// Never the secret: a key ring ends up in logs when an issue fails.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "TokenKey {{ kid: {:?}, state: {} }}", self.kid, self.state.as_str())
    }
}

/// A tenant's keys, active first, then verify-only and retired ones, newest kid first within each.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct KeyRing {
    tenant: String,
    keys: Vec<TokenKey>,
}

impl KeyRing {
    /// The ring from `gk.token_keys` rows `(kid, secret, active, retired)`. Refuses what the
    /// table's constraints forbid (two active keys, an active retired key) and what they do not
    /// catch but would make a key useless (an empty secret, the same kid twice).
    pub fn new<I>(tenant: &str, rows: I) -> Result<KeyRing, String>
    where
        I: IntoIterator<Item = (String, Vec<u8>, bool, bool)>,
    {
        let mut keys: Vec<TokenKey> = Vec::new();
        for (kid, secret, active, retired) in rows {
            let state = KeyState::of(active, retired).map_err(|why| format!("{} key {}: {}", tenant, kid, why))?;
            if secret.is_empty() {
                return Err(format!("{} key {}: empty secret", tenant, kid));
            }
            if keys.iter().any(|k| k.kid == kid) {
                return Err(format!("{} key {}: listed twice", tenant, kid));
            }
            keys.push(TokenKey { kid, secret, state });
        }
        if keys.iter().filter(|k| k.state == KeyState::Active).count() > 1 {
            return Err(format!("{} has more than one active key", tenant));
        }
        keys.sort_by(|a, b| a.state.cmp(&b.state).then_with(|| b.kid.cmp(&a.kid)));
        Ok(KeyRing { tenant: tenant.to_string(), keys })
    }

    pub fn tenant(&self) -> &str {
        &self.tenant
    }

    pub fn keys(&self) -> &[TokenKey] {
        &self.keys
    }

    pub fn get(&self, kid: &str) -> Option<&TokenKey> {
        self.keys.iter().find(|k| k.kid == kid)
    }

    /// The key that signs a root token issued now.
    pub fn signing(&self) -> Option<&TokenKey> {
        self.keys.iter().find(|k| k.state.signs())
    }

    /// The keys that verify, active first.
    pub fn verifying(&self) -> impl Iterator<Item = &TokenKey> {
        self.keys.iter().filter(|k| k.state.verifies())
    }

    /// The secrets a snapshot holds for this tenant (`ConfigRows::verify_keys`): every key that
    /// verifies, the active one first, then by kid, newest first, as gk-core's loader orders them.
    pub fn verify_set(&self) -> Vec<Vec<u8>> {
        self.verifying().map(|k| k.secret.clone()).collect()
    }

    /// The key to sign with now: the database's active key, provided the gateway's snapshot already
    /// verifies with it (`loaded`, from `keys::verify_keys`). Right after a rotation the database
    /// can be a notification ahead of the snapshot; a token signed with a key this gateway does not
    /// yet hold would be refused by the gateway that issued it, so the issue is refused instead and
    /// the client asks again. The previous key is never used to sign: it stopped signing when it
    /// was rotated out.
    pub fn signer(&self, loaded: &[&[u8]]) -> Result<&TokenKey, AppError> {
        let Some(key) = self.signing() else {
            return Err(AppError::new("internal", "oauth").detail(format!("{} has no active token key", self.tenant)));
        };
        if !loaded.iter().any(|s| *s == key.secret.as_slice()) {
            return Err(AppError::new("internal", "oauth")
                .detail(format!("the gateway has not loaded {}'s key {} yet (rotated moments ago?); retry", self.tenant, key.kid)));
        }
        Ok(key)
    }

    /// The key whose signature a token's root carries (`gk1.<claims>.<sig>`, everything before a
    /// first `~`), whatever the key's state: the question an operator asks before retiring a key.
    /// `None` when no key of this tenant signed it or the token is not of the root format.
    pub fn signed_by(&self, token: &str) -> Option<&TokenKey> {
        let root = token.split('~').next().unwrap_or(token);
        let mut parts = root.split('.');
        let (Some("gk1"), Some(body), Some(sig), None) = (parts.next(), parts.next(), parts.next(), parts.next()) else {
            return None;
        };
        let want = URL_SAFE_NO_PAD.decode(sig).ok()?;
        self.keys.iter().find(|k| {
            Hmac::<Sha256>::new_from_slice(&k.secret)
                .map(|mut mac| {
                    mac.update(b"gk1.");
                    mac.update(body.as_bytes());
                    mac.verify_slice(&want).is_ok()
                })
                .unwrap_or(false)
        })
    }

    /// The ring after a rotation to a new key (`gatectl credentials rotate-key`): `kid` becomes
    /// active and the previously active key verify-only. Nothing is retired by a rotation.
    pub fn rotate(&self, kid: &str, secret: Vec<u8>) -> Result<KeyRing, String> {
        if self.get(kid).is_some() {
            return Err(format!("{} already has a key {}", self.tenant, kid));
        }
        let mut rows: Vec<(String, Vec<u8>, bool, bool)> = self
            .keys
            .iter()
            .map(|k| {
                let state = if k.state == KeyState::Active { KeyState::VerifyOnly } else { k.state };
                let (active, retired) = state.flags();
                (k.kid.clone(), k.secret.clone(), active, retired)
            })
            .collect();
        rows.push((kid.to_string(), secret, true, false));
        KeyRing::new(&self.tenant, rows)
    }

    /// The ring after retiring `kid` (`gatectl credentials retire-key`): only a verify-only key can
    /// be retired. Every token its signature is on stops verifying, children included.
    pub fn retire(&self, kid: &str) -> Result<KeyRing, String> {
        match self.get(kid).map(|k| k.state) {
            None => return Err(format!("{} has no key {}", self.tenant, kid)),
            Some(KeyState::Active) => return Err(format!("{} key {} is active; rotate first", self.tenant, kid)),
            Some(KeyState::Retired) => return Err(format!("{} key {} is already retired", self.tenant, kid)),
            Some(KeyState::VerifyOnly) => {}
        }
        let rows = self.keys.iter().map(|k| {
            let state = if k.kid == kid { KeyState::Retired } else { k.state };
            let (active, retired) = state.flags();
            (k.kid.clone(), k.secret.clone(), active, retired)
        });
        KeyRing::new(&self.tenant, rows)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn row(kid: &str, byte: u8, active: bool, retired: bool) -> (String, Vec<u8>, bool, bool) {
        (kid.to_string(), vec![byte; 32], active, retired)
    }

    fn ring() -> KeyRing {
        KeyRing::new("t-devco", vec![row("k1", 1, false, true), row("k3", 3, true, false), row("k2", 2, false, false)]).expect("a valid ring")
    }

    #[test]
    fn states_come_from_the_two_flags() {
        assert_eq!(KeyState::of(true, false), Ok(KeyState::Active));
        assert_eq!(KeyState::of(false, false), Ok(KeyState::VerifyOnly));
        assert_eq!(KeyState::of(false, true), Ok(KeyState::Retired));
        assert!(KeyState::of(true, true).is_err());
        for s in [KeyState::Active, KeyState::VerifyOnly, KeyState::Retired] {
            let (a, r) = s.flags();
            assert_eq!(KeyState::of(a, r), Ok(s));
        }
        assert!(KeyState::Active.signs() && KeyState::Active.verifies());
        assert!(!KeyState::VerifyOnly.signs() && KeyState::VerifyOnly.verifies());
        assert!(!KeyState::Retired.signs() && !KeyState::Retired.verifies());
    }

    #[test]
    fn the_ring_orders_active_then_verify_only_then_retired() {
        let r = ring();
        let kids: Vec<&str> = r.keys().iter().map(|k| k.kid.as_str()).collect();
        assert_eq!(kids, vec!["k3", "k2", "k1"]);
        assert_eq!(r.signing().map(|k| k.kid.as_str()), Some("k3"));
        let verifying: Vec<&str> = r.verifying().map(|k| k.kid.as_str()).collect();
        assert_eq!(verifying, vec!["k3", "k2"]);
        assert_eq!(r.verify_set(), vec![vec![3u8; 32], vec![2u8; 32]]);
    }

    #[test]
    fn verify_only_keys_order_newest_first() {
        let r = KeyRing::new("t-a", vec![row("k3", 1, false, false), row("k7", 3, true, false), row("k5", 2, false, false)]);
        let kids: Vec<String> = r.map(|r| r.keys().iter().map(|k| k.kid.clone()).collect()).unwrap_or_default();
        assert_eq!(kids, vec!["k7", "k5", "k3"]);
    }

    #[test]
    fn impossible_rings_are_refused() {
        assert!(KeyRing::new("t-a", vec![row("k1", 1, true, false), row("k2", 2, true, false)]).is_err());
        assert!(KeyRing::new("t-a", vec![row("k1", 1, true, true)]).is_err());
        assert!(KeyRing::new("t-a", vec![("k1".into(), Vec::new(), true, false)]).is_err());
        assert!(KeyRing::new("t-a", vec![row("k1", 1, true, false), row("k1", 2, false, false)]).is_err());
    }

    #[test]
    fn a_ring_with_no_active_key_signs_nothing() {
        let r = KeyRing::new("t-a", vec![row("k1", 1, false, false)]);
        assert_eq!(r.as_ref().ok().and_then(|r| r.signing()).map(|k| k.kid.clone()), None);
        let loaded: Vec<&[u8]> = vec![&[1u8; 32]];
        assert_eq!(r.ok().and_then(|r| r.signer(&loaded).err()).map(|e| e.code), Some("internal"));
    }

    #[test]
    fn the_signer_is_the_active_key_once_the_gateway_holds_it() {
        let r = ring();
        let three = [3u8; 32];
        let two = [2u8; 32];
        assert_eq!(r.signer(&[&three, &two]).map(|k| k.kid.clone()).ok(), Some("k3".to_string()));
        // The snapshot still holds the keys from before the rotation: refuse, never sign with k2.
        let err = r.signer(&[&two]).err();
        assert_eq!(err.as_ref().map(|e| e.code), Some("internal"));
        assert!(err.and_then(|e| e.detail).unwrap_or_default().contains("has not loaded"));
    }

    #[test]
    fn rotation_demotes_the_active_key_to_verify_only() {
        let r = ring().rotate("k4", vec![4u8; 32]);
        let states: Vec<(String, KeyState)> =
            r.map(|r| r.keys().iter().map(|k| (k.kid.clone(), k.state)).collect()).unwrap_or_default();
        assert_eq!(
            states,
            vec![
                ("k4".to_string(), KeyState::Active),
                ("k3".to_string(), KeyState::VerifyOnly),
                ("k2".to_string(), KeyState::VerifyOnly),
                ("k1".to_string(), KeyState::Retired),
            ]
        );
        assert!(ring().rotate("k2", vec![9u8; 32]).is_err(), "a kid is never reused");
    }

    #[test]
    fn only_a_verify_only_key_can_be_retired() {
        let r = ring();
        assert!(r.retire("k3").is_err(), "the active key");
        assert!(r.retire("k1").is_err(), "already retired");
        assert!(r.retire("k9").is_err(), "no such key");
        let after = r.retire("k2");
        assert_eq!(after.as_ref().ok().and_then(|r| r.get("k2")).map(|k| k.state), Some(KeyState::Retired));
        assert_eq!(after.map(|r| r.verify_set()).unwrap_or_default(), vec![vec![3u8; 32]]);
    }

    #[test]
    fn signed_by_names_the_key_of_the_root() {
        let r = ring();
        let claims = crate::token::Claims {
            jti: "t-1".into(),
            ten: "t-devco".into(),
            sub: "integration".into(),
            scp: vec!["orders:read".into()],
            exp: 4_000_000_000,
            pfx: None,
            par: None,
        };
        let under_k2 = crate::token::sign(&[2u8; 32], &claims).unwrap_or_default();
        let under_k1 = crate::token::sign(&[1u8; 32], &claims).unwrap_or_default();
        let foreign = crate::token::sign(&[7u8; 32], &claims).unwrap_or_default();
        assert_eq!(r.signed_by(&under_k2).map(|k| k.kid.as_str()), Some("k2"));
        assert_eq!(r.signed_by(&under_k1).map(|k| (k.kid.as_str(), k.state)), Some(("k1", KeyState::Retired)));
        assert_eq!(r.signed_by(&foreign).map(|k| k.kid.as_str()), None);
        // A child carries its root's signature first; the caveats after `~` do not change the key.
        let child = format!("{}~e30.c2ln", under_k2);
        assert_eq!(r.signed_by(&child).map(|k| k.kid.as_str()), Some("k2"));
        assert_eq!(r.signed_by("gkk_0123"), None);
        assert_eq!(r.signed_by("gk1.only-two"), None);
    }

    #[test]
    fn debug_never_prints_a_secret() {
        let k = TokenKey { kid: "k1".into(), secret: b"super-secret-bytes".to_vec(), state: KeyState::Active };
        let shown = format!("{:?}", k);
        assert!(shown.contains("k1") && shown.contains("active"));
        assert!(!shown.contains("super"), "{}", shown);
        assert!(!format!("{:?}", ring()).contains("[3, 3"), "the ring's Debug shows no secret bytes");
    }
}
