//! Time (C1, ADR 0007). Business time (token expiry, refill, `Retry-After`, audit `at`) comes only
//! from `now()`: the system clock in production, a manual clock under `GK_CLOCK=manual` that starts
//! at `GK_CLOCK_START` and moves only through `advance` (`POST /admin/clock`, `gatectl clock
//! advance`). Liveness time (upstream timeouts, pacing) comes from `real()`.
use std::sync::atomic::{AtomicBool, AtomicI64, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

static MANUAL: AtomicBool = AtomicBool::new(false);
static MANUAL_MS: AtomicI64 = AtomicI64::new(0);

/// Milliseconds since the Unix epoch, in business time.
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
        self.0.div_euclid(1000)
    }
}

/// 2026-03-02T09:00:00Z, the manual clock's start when `GK_CLOCK_START` is not set.
pub const DEFAULT_START: &str = "2026-03-02T09:00:00Z";

pub fn init_from_env() {
    if std::env::var("GK_CLOCK").map(|v| v == "manual").unwrap_or(false) {
        let start = std::env::var("GK_CLOCK_START").unwrap_or_else(|_| DEFAULT_START.to_string());
        let ms = parse_rfc3339(&start).or_else(|| parse_rfc3339(DEFAULT_START)).unwrap_or(0);
        MANUAL_MS.store(ms, Ordering::SeqCst);
        MANUAL.store(true, Ordering::SeqCst);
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
        return Err("the clock is not manual");
    }
    let step = d.as_millis() as i64;
    Ok(Millis(MANUAL_MS.fetch_add(step, Ordering::SeqCst) + step))
}

/// Liveness time (timeouts, pacing): never business time.
pub fn real() -> Instant {
    Instant::now()
}

pub fn is_manual() -> bool {
    MANUAL.load(Ordering::Relaxed)
}

/// `YYYY-MM-DDTHH:MM:SSZ` (an optional fraction is ignored) to milliseconds since the epoch.
pub fn parse_rfc3339(s: &str) -> Option<i64> {
    let b = s.as_bytes();
    if b.len() < 20 || b[4] != b'-' || b[7] != b'-' || b[10] != b'T' || b[13] != b':' || b[16] != b':' || !s.ends_with('Z') {
        return None;
    }
    let num = |r: std::ops::Range<usize>| s.get(r).and_then(|x| x.parse::<i64>().ok());
    let (y, mo, d, h, mi, se) = (num(0..4)?, num(5..7)?, num(8..10)?, num(11..13)?, num(14..16)?, num(17..19)?);
    Some((days_from_civil(y, mo, d) * 86_400 + h * 3600 + mi * 60 + se) * 1000)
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

/// `90`, `90s`, `15m`, `2h`, `1d` to a duration.
pub fn parse_duration(s: &str) -> Option<Duration> {
    let s = s.trim();
    let (num, unit) = s.split_at(s.find(|c: char| !c.is_ascii_digit()).unwrap_or(s.len()));
    let n: u64 = num.parse().ok()?;
    let secs = match unit {
        "" | "s" => n,
        "m" => n * 60,
        "h" => n * 3600,
        "d" => n * 86_400,
        _ => return None,
    };
    Some(Duration::from_secs(secs))
}
