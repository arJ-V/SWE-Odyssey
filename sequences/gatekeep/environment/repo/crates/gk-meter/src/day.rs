//! Billing days. A day is a UTC calendar day of business time (ADR 0007): the records whose `at` is
//! at or after its midnight and before the next. Invoices are cut in UTC whatever the tenant's
//! time zone (ADR 0012), so a day means the same records for finance, support and the tenant.
//!
//! "Today" is the house clock's (`gk_core::clock::now`): the system clock, or the manual clock on a
//! workstation that runs with `GK_CLOCK=manual`, so that a workstation's yesterday is the last day
//! of its access history.
use gk_core::clock::{self, Millis};

const DAY_MS: i64 = 86_400_000;

/// A UTC calendar day, as days since 1970-01-01.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Day(pub i64);

impl Day {
    /// `YYYY-MM-DD`; also `today` and `yesterday` (house clock).
    pub fn parse(text: &str) -> Result<Day, String> {
        let t = text.trim();
        match t {
            "today" => return Ok(Day::today()),
            "yesterday" => return Ok(Day::today().prev()),
            _ => {}
        }
        let ms = (t.len() == 10).then(|| clock::parse_rfc3339(&format!("{}T00:00:00Z", t))).flatten();
        let day = ms.map(|ms| Day(ms.div_euclid(DAY_MS))).ok_or_else(|| format!("{} is not a day (YYYY-MM-DD)", text))?;
        // The clock's parser takes any day number up to 99; a day that does not format back to
        // itself (February 30th) is not on the calendar.
        if day.to_string() != t {
            return Err(format!("{} is not a day of the calendar", text));
        }
        Ok(day)
    }

    pub fn today() -> Day {
        Day::of(clock::now())
    }

    pub fn of(at: Millis) -> Day {
        Day(at.0.div_euclid(DAY_MS))
    }

    pub fn prev(self) -> Day {
        Day(self.0 - 1)
    }

    pub fn next(self) -> Day {
        Day(self.0 + 1)
    }

    /// Midnight starting the day, RFC 3339.
    pub fn start(self) -> String {
        clock::format_rfc3339(Millis(self.0 * DAY_MS))
    }

    /// Midnight ending the day (the next day's start), RFC 3339: the window is `[start, end)`.
    pub fn end(self) -> String {
        self.next().start()
    }

    /// Whether the day has ended by the house clock (its records are final once the access writer
    /// has flushed: 200 ms after the day ends).
    pub fn is_over(self) -> bool {
        self < Day::today()
    }
}

impl std::fmt::Display for Day {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.start()[..10])
    }
}

/// An inclusive run of days: `2026-02-20`, `2026-02-20..2026-02-24`, `yesterday`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Days {
    pub first: Day,
    pub last: Day,
}

/// The most days one run covers: two months of daily rows is what finance re-exports at most.
pub const MAX_DAYS: i64 = 62;

impl Days {
    pub fn parse(text: &str) -> Result<Days, String> {
        let days = match text.trim().split_once("..") {
            Some((a, b)) => Days { first: Day::parse(a)?, last: Day::parse(b)? },
            None => {
                let d = Day::parse(text)?;
                Days { first: d, last: d }
            }
        };
        if days.last < days.first {
            return Err(format!("{}: the last day is before the first", text));
        }
        if days.len() > MAX_DAYS {
            return Err(format!("{}: {} days; one run covers at most {}", text, days.len(), MAX_DAYS));
        }
        Ok(days)
    }

    pub fn len(&self) -> i64 {
        self.last.0 - self.first.0 + 1
    }

    pub fn is_empty(&self) -> bool {
        self.len() <= 0
    }

    pub fn iter(&self) -> impl Iterator<Item = Day> {
        (self.first.0..=self.last.0).map(Day)
    }
}

impl std::fmt::Display for Days {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        if self.first == self.last {
            write!(f, "{}", self.first)
        } else {
            write!(f, "{}..{}", self.first, self.last)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_day_round_trips_and_has_a_half_open_window() {
        let d = Day::parse("2026-02-24").unwrap();
        assert_eq!(d.to_string(), "2026-02-24");
        assert_eq!(d.start(), "2026-02-24T00:00:00Z");
        assert_eq!(d.end(), "2026-02-25T00:00:00Z");
        assert_eq!(d.next().prev(), d);
    }

    #[test]
    fn days_that_are_not_days_are_refused() {
        for bad in ["2026-2-24", "2026-02-30", "2026-13-01", "2026-00-10", "24.02.2026", "", "2026-02-24T00:00:00Z"] {
            assert!(Day::parse(bad).is_err(), "{:?} parsed", bad);
        }
        assert!(Day::parse("2028-02-29").is_ok());
        assert!(Day::parse("2026-02-29").is_err());
    }

    #[test]
    fn runs_of_days() {
        let r = Days::parse("2026-02-20..2026-02-24").unwrap();
        assert_eq!(r.len(), 5);
        assert_eq!(r.iter().last().unwrap().to_string(), "2026-02-24");
        assert_eq!(r.to_string(), "2026-02-20..2026-02-24");
        assert_eq!(Days::parse("2026-02-20").unwrap().len(), 1);
        assert!(Days::parse("2026-02-24..2026-02-20").is_err());
        assert!(Days::parse("2026-01-01..2026-06-01").unwrap_err().contains("at most"));
    }

    #[test]
    fn the_day_of_an_instant_is_its_utc_date() {
        let ms = clock::parse_rfc3339("2026-02-24T23:59:59Z").unwrap();
        assert_eq!(Day::of(Millis(ms)).to_string(), "2026-02-24");
        assert_eq!(Day::of(Millis(ms + 1000)).to_string(), "2026-02-25");
    }
}
