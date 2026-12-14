//! Browser sessions for the HTML pages. An operator signs in with their console token
//! (`POST /ui/login`); the console keeps a session in memory and sets a cookie naming it
//! (`gkc_session`, `HttpOnly`, `SameSite=Strict`, path `/`). The token itself is never put in a
//! cookie or a page.
//!
//! Every form the pages render carries the session's CSRF value in a hidden field (`csrf`), and
//! every `POST` under `/ui/` is refused (403 `csrf`) unless it matches. Sessions live in this
//! process only: restarting the console signs everyone out, which is what we want after an operator
//! file change. Expiry is liveness time (`clock::real()`), not business time: a manual clock that
//! never moves must not keep sessions alive forever.
use crate::random;
use std::collections::HashMap;
use std::sync::Mutex;
use std::time::{Duration, Instant};

pub const COOKIE: &str = "gkc_session";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Session {
    pub operator: String,
    pub csrf: String,
}

struct Entry {
    session: Session,
    expires: Instant,
}

pub struct Sessions {
    ttl: Duration,
    map: Mutex<HashMap<String, Entry>>,
}

impl Sessions {
    pub fn new(ttl_s: i64) -> Sessions {
        Sessions { ttl: Duration::from_secs(ttl_s.max(60) as u64), map: Mutex::new(HashMap::new()) }
    }

    fn lock(&self) -> std::sync::MutexGuard<'_, HashMap<String, Entry>> {
        match self.map.lock() {
            Ok(g) => g,
            Err(poisoned) => poisoned.into_inner(),
        }
    }

    /// Start a session for `operator`; returns its id (the cookie's value).
    pub fn start(&self, operator: &str) -> Result<(String, Session), crate::error::ConsoleError> {
        let id = random::url_safe(24)?;
        let session = Session { operator: operator.to_string(), csrf: random::url_safe(18)? };
        let now = gk_core::clock::real();
        let mut map = self.lock();
        map.retain(|_, e| e.expires > now);
        map.insert(id.clone(), Entry { session: session.clone(), expires: now + self.ttl });
        Ok((id, session))
    }

    /// The live session `id` names.
    pub fn get(&self, id: &str) -> Option<Session> {
        let now = gk_core::clock::real();
        let map = self.lock();
        map.get(id).filter(|e| e.expires > now).map(|e| e.session.clone())
    }

    pub fn end(&self, id: &str) {
        self.lock().remove(id);
    }

    pub fn len(&self) -> usize {
        let now = gk_core::clock::real();
        self.lock().values().filter(|e| e.expires > now).count()
    }

    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
}

/// The value of cookie `name` in a `Cookie` header.
pub fn cookie<'a>(header: &'a str, name: &str) -> Option<&'a str> {
    header.split(';').map(str::trim).find_map(|kv| kv.split_once('=').filter(|(k, _)| *k == name).map(|(_, v)| v))
}

/// `Set-Cookie` for a new session; `secure` adds `Secure` (behind TLS).
pub fn set_cookie(id: &str, ttl_s: i64, secure: bool) -> String {
    format!("{}={}; Path=/; HttpOnly; SameSite=Strict; Max-Age={}{}", COOKIE, id, ttl_s, if secure { "; Secure" } else { "" })
}

pub fn clear_cookie() -> String {
    format!("{}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0", COOKIE)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sessions_start_and_end() {
        let s = Sessions::new(3600);
        let (id, sess) = s.start("am:alice").unwrap();
        assert_eq!(s.get(&id).unwrap(), sess);
        assert_eq!(sess.operator, "am:alice");
        assert!(!sess.csrf.is_empty());
        assert_eq!(s.len(), 1);
        s.end(&id);
        assert!(s.get(&id).is_none());
        assert!(s.is_empty());
    }

    #[test]
    fn sessions_are_distinct() {
        let s = Sessions::new(3600);
        let (a, sa) = s.start("am:alice").unwrap();
        let (b, sb) = s.start("am:alice").unwrap();
        assert_ne!(a, b);
        assert_ne!(sa.csrf, sb.csrf);
    }

    #[test]
    fn cookies() {
        assert_eq!(cookie("a=1; gkc_session=xyz; b=2", COOKIE), Some("xyz"));
        assert_eq!(cookie("gkc_session=", COOKIE), Some(""));
        assert_eq!(cookie("other=1", COOKIE), None);
        assert_eq!(cookie("gkc_sessionx=1", COOKIE), None);
        let set = set_cookie("abc", 600, false);
        assert!(set.starts_with("gkc_session=abc; Path=/; HttpOnly; SameSite=Strict"));
        assert!(!set.contains("Secure"));
        assert!(set_cookie("abc", 600, true).ends_with("; Secure"));
        assert!(clear_cookie().contains("Max-Age=0"));
    }
}
