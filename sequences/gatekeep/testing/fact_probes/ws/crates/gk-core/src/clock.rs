//! Business time (C1): the system clock, or a manual clock under GK_CLOCK=manual.
use std::sync::atomic::{AtomicBool, AtomicI64, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

static MANUAL: AtomicBool = AtomicBool::new(false);
static MANUAL_MS: AtomicI64 = AtomicI64::new(0);

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Millis(pub i64);

impl Millis {
    pub fn plus(self, d: Duration) -> Millis {
        Millis(self.0 + d.as_millis() as i64)
    }
    pub fn since(self, earlier: Millis) -> Duration {
        Duration::from_millis((self.0 - earlier.0).max(0) as u64)
    }
    pub fn as_secs(self) -> i64 {
        self.0 / 1000
    }
}

pub fn init_from_env() {
    if std::env::var("GK_CLOCK").map(|v| v == "manual").unwrap_or(false) {
        MANUAL.store(true, Ordering::SeqCst);
        let start = std::env::var("GK_CLOCK_START").ok().and_then(|s| parse_rfc3339(&s)).unwrap_or(1_772_442_000_000);
        MANUAL_MS.store(start, Ordering::SeqCst);
    }
}

pub fn now() -> Millis {
    if MANUAL.load(Ordering::Relaxed) {
        Millis(MANUAL_MS.load(Ordering::SeqCst))
    } else {
        let d = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
        Millis(d.as_millis() as i64)
    }
}

pub fn advance(d: Duration) -> Result<Millis, &'static str> {
    if !MANUAL.load(Ordering::Relaxed) {
        return Err("clock is not manual");
    }
    let v = MANUAL_MS.fetch_add(d.as_millis() as i64, Ordering::SeqCst) + d.as_millis() as i64;
    Ok(Millis(v))
}

/// Liveness time (timeouts, pacing).
pub fn real() -> Instant {
    Instant::now()
}

pub fn is_manual() -> bool {
    MANUAL.load(Ordering::Relaxed)
}

/// A small RFC 3339 parser for `YYYY-MM-DDTHH:MM:SSZ`.
pub fn parse_rfc3339(s: &str) -> Option<i64> {
    let b = s.as_bytes();
    if b.len() < 20 || b[4] != b'-' || b[7] != b'-' || b[10] != b'T' || b[13] != b':' || b[16] != b':' {
        return None;
    }
    let num = |r: std::ops::Range<usize>| s.get(r).and_then(|x| x.parse::<i64>().ok());
    let (y, mo, d, h, mi, se) = (num(0..4)?, num(5..7)?, num(8..10)?, num(11..13)?, num(14..16)?, num(17..19)?);
    let days = days_from_civil(y, mo, d);
    Some(((days * 86_400) + h * 3600 + mi * 60 + se) * 1000)
}

fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146_097 + doe - 719_468
}

pub fn format_rfc3339(ms: Millis) -> String {
    let secs = ms.0.div_euclid(1000);
    let days = secs.div_euclid(86_400);
    let rem = secs.rem_euclid(86_400);
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z", y, m, d, rem / 3600, (rem / 60) % 60, rem % 60)
}
