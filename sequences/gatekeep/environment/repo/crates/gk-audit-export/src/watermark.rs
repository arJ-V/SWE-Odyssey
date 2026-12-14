//! How far it is safe to ship. `audit.events.id` comes from a sequence when a row is inserted, but
//! the row becomes visible when its transaction commits: the gateway's audit writer, the console
//! and the gatectl tools insert concurrently, so id 41 can become visible after id 42. An export
//! that moved its cursor past 42 the moment it saw it would never ship 41.
//!
//! The watermark is the highest id at or below which every id is accounted for: either seen, or
//! missing for longer than the grace period. A missing id that stays missing is an insert that
//! rolled back (or a sequence value that was never used), and after the grace it is passed over.
//! Destinations ship only ids at or below the watermark.
//!
//! Time here is liveness time (`Instant`, ADR 0007): the grace is about how long a transaction stays
//! open, not about business time.
use std::time::{Duration, Instant};

/// The default grace: much longer than any insert's transaction, short enough that a rolled-back
/// id delays a tenant's SIEM by less than a minute.
pub const DEFAULT_GRACE: Duration = Duration::from_secs(30);

#[derive(Debug, Clone)]
pub struct Watermark {
    safe: i64,
    /// Ranges of missing ids above `safe` (inclusive bounds), with when each was first missed.
    gaps: Vec<(i64, i64, Instant)>,
    grace: Duration,
}

impl Watermark {
    pub fn new(start: i64, grace: Duration) -> Watermark {
        Watermark { safe: start, gaps: Vec::new(), grace }
    }

    pub fn safe(&self) -> i64 {
        self.safe
    }

    /// Missing ids still within the grace, for the status file.
    pub fn waiting_on(&self) -> i64 {
        self.gaps.iter().map(|(a, b, _)| b - a + 1).sum()
    }

    /// `ids`: the ids visible above `safe()`, ascending (a prefix of them: whatever one scan
    /// returned). Returns the new watermark.
    pub fn observe(&mut self, ids: &[i64], now: Instant) -> i64 {
        let mut missing: Vec<(i64, i64)> = Vec::new();
        let mut expected = self.safe + 1;
        for &id in ids {
            if id < expected {
                continue;
            }
            if id > expected {
                missing.push((expected, id - 1));
            }
            expected = id + 1;
        }
        // Each range keeps the oldest first-missed time of the earlier ranges it overlaps: a gap
        // seen in the last pass and still there now has been missing since then.
        let gaps: Vec<(i64, i64, Instant)> = missing
            .iter()
            .map(|&(a, b)| {
                let since = self.gaps.iter().filter(|(ga, gb, _)| *ga <= b && a <= *gb).map(|(_, _, t)| *t).min().unwrap_or(now);
                (a, b, since)
            })
            .collect();
        let horizon = ids.last().copied().unwrap_or(self.safe).max(self.safe);
        // The first gap still within the grace stops the watermark below it; older gaps are
        // rolled-back inserts and do not.
        let young = gaps.iter().find(|&&(_, _, since)| now.saturating_duration_since(since) < self.grace);
        let safe = match young {
            Some(&(a, _, _)) => a - 1,
            None => horizon,
        };
        self.safe = safe.max(self.safe);
        self.gaps = gaps.into_iter().filter(|(_, b, _)| *b > self.safe).collect();
        self.safe
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const GRACE: Duration = Duration::from_secs(30);

    #[test]
    fn contiguous_ids_move_the_watermark_to_the_last() {
        let mut w = Watermark::new(0, GRACE);
        let t = Instant::now();
        assert_eq!(w.observe(&[1, 2, 3], t), 3);
        assert_eq!(w.observe(&[4], t), 4);
        assert_eq!(w.observe(&[], t), 4);
        assert_eq!(w.waiting_on(), 0);
    }

    #[test]
    fn a_gap_holds_the_watermark_until_it_fills() {
        let mut w = Watermark::new(40, GRACE);
        let t = Instant::now();
        assert_eq!(w.observe(&[42, 43], t), 40);
        assert_eq!(w.waiting_on(), 1);
        // 41 commits a moment later.
        assert_eq!(w.observe(&[41, 42, 43], t + Duration::from_millis(300)), 43);
        assert_eq!(w.waiting_on(), 0);
    }

    #[test]
    fn a_gap_that_outlasts_the_grace_is_passed_over() {
        let mut w = Watermark::new(0, GRACE);
        let t = Instant::now();
        assert_eq!(w.observe(&[1, 2, 5, 6], t), 2);
        assert_eq!(w.waiting_on(), 2);
        assert_eq!(w.observe(&[5, 6], t + Duration::from_secs(10)), 2);
        assert_eq!(w.observe(&[5, 6, 7], t + Duration::from_secs(31)), 7);
        assert_eq!(w.waiting_on(), 0);
    }

    #[test]
    fn the_first_young_gap_stops_the_watermark_even_after_old_ones() {
        let mut w = Watermark::new(0, GRACE);
        let t = Instant::now();
        w.observe(&[2, 3], t);
        // At t+31 the gap at 1 is old; a new gap at 4 is young.
        assert_eq!(w.observe(&[2, 3, 5], t + Duration::from_secs(31)), 3);
        assert_eq!(w.observe(&[5], t + Duration::from_secs(62)), 5);
    }
}
