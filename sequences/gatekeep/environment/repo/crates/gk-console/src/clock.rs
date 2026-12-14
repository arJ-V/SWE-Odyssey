//! Business time for console writes (ADR 0007): `updated_at` of a tenant setting, `at` of the
//! change's audit entry, `issued_at` of a key the console records.
//!
//! The gateway owns business time. A console write asks the running gateway's admin listener
//! (`GET /admin/clock`), so that a workstation on the manual clock stamps console writes with the
//! time the gateway would use; when no gateway answers, the console falls back to its own house
//! clock (`gk_core::clock`, the system clock unless `GK_CLOCK=manual`). Nothing here reads the
//! system clock directly.
use crate::gateway::Gateway;

/// Where the last answer came from, for the page footer and `GET /api/v1/whoami`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Source {
    Gateway,
    GatewayManual,
    Console,
}

pub async fn business_now_with_source(gateway: &Gateway) -> (i64, Source) {
    match gateway.clock().await {
        Ok((secs, true)) => (secs, Source::GatewayManual),
        Ok((secs, false)) => (secs, Source::Gateway),
        Err(_) => (gk_core::clock::now().as_secs(), Source::Console),
    }
}

pub async fn business_now(gateway: &Gateway) -> i64 {
    business_now_with_source(gateway).await.0
}

/// Unix seconds as `YYYY-MM-DDTHH:MM:SSZ`.
pub fn fmt(secs: i64) -> String {
    gk_core::clock::format_rfc3339(gk_core::clock::Millis(secs.saturating_mul(1000)))
}

/// Unix seconds as `YYYY-MM-DD`.
pub fn fmt_day(secs: i64) -> String {
    let mut s = fmt(secs);
    s.truncate(10);
    s
}

/// How far `then` is from `now`, for tables: `in 3d`, `5h ago`, `now`.
pub fn relative(then: i64, now: i64) -> String {
    let d = then - now;
    let a = d.unsigned_abs();
    let text = if a < 60 {
        return "now".to_string();
    } else if a < 3600 {
        format!("{}m", a / 60)
    } else if a < 86_400 {
        format!("{}h", a / 3600)
    } else {
        format!("{}d", a / 86_400)
    };
    if d > 0 {
        format!("in {}", text)
    } else {
        format!("{} ago", text)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn formats_unix_seconds() {
        assert_eq!(fmt(0), "1970-01-01T00:00:00Z");
        assert_eq!(fmt(1_772_442_000), "2026-03-02T09:00:00Z");
        assert_eq!(fmt_day(1_772_442_000), "2026-03-02");
    }

    #[test]
    fn relative_times() {
        assert_eq!(relative(100, 100), "now");
        assert_eq!(relative(100 + 59, 100), "now");
        assert_eq!(relative(100 + 120, 100), "in 2m");
        assert_eq!(relative(100, 100 + 7200), "2h ago");
        assert_eq!(relative(100 + 3 * 86_400, 100), "in 3d");
    }
}
