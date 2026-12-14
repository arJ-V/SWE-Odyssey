//! The export's passes. A pass:
//!
//! 1. scans the ids above the watermark and moves it (watermark.rs);
//! 2. for each destination not waiting out a failure, reads its tenant's entries above its cursor
//!    and up to the watermark, a batch at a time, keeps the kinds it takes, delivers them and,
//!    when the sink accepted, moves the cursor to the last id read (entries of kinds it does not
//!    take are passed over with the rest);
//! 3. writes `status.json`.
//!
//! One destination's failure never holds up another: each has its own cursor and its own backoff
//! (doubling from one second up to the configured maximum, or the relay's `Retry-After`). A
//! rejected batch waits the maximum and is tried again, so a fixed relay picks up where it stopped.
use crate::cursor::Store;
use crate::destinations::{Destination, Start};
use crate::entry::Entry;
use crate::sink::{Outcome, Sink};
use crate::source::Source;
use crate::watermark::Watermark;
use serde_json::json;
use std::time::{Duration, Instant};

/// Batches one destination may send in one pass, so one busy tenant does not starve the rest.
pub const BATCHES_PER_PASS: usize = 20;
/// Ids the watermark scans per pass.
pub const SCAN: i64 = 20_000;

pub struct Dest {
    pub spec: Destination,
    pub sink: Sink,
    pub cursor: i64,
    pub failures: u32,
    pub not_before: Option<Instant>,
    pub last_error: Option<String>,
    pub delivered: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Settings {
    pub batch: i64,
    pub grace: Duration,
    pub max_backoff: Duration,
}

#[derive(Debug, Default, Clone, PartialEq, Eq)]
pub struct PassReport {
    /// Entries delivered in this pass, all destinations.
    pub delivered: u64,
    /// Destinations waiting out a failure.
    pub failing: usize,
    /// Every destination's cursor is at the watermark and no id is held.
    pub caught_up: bool,
    pub watermark: i64,
}

pub fn backoff(failures: u32, max: Duration) -> Duration {
    let exp = failures.saturating_sub(1).min(20);
    Duration::from_secs(1u64 << exp).min(max)
}

pub struct Exporter<S: Source> {
    pub source: S,
    pub store: Store,
    pub dests: Vec<Dest>,
    pub watermark: Watermark,
    pub settings: Settings,
    /// Set when the table's highest id is below a cursor: the database was restored under the
    /// export (status says so; `cursor set` fixes it).
    pub ahead: Vec<String>,
    pub passes: u64,
}

impl<S: Source> Exporter<S> {
    /// Cursors from the store, or from each destination's `start` for a new one.
    pub async fn start(source: S, store: Store, dests: Vec<(Destination, Sink)>, settings: Settings) -> Result<Exporter<S>, String> {
        let (lowest, highest) = source.bounds().await?;
        let mut out = Vec::with_capacity(dests.len());
        for (spec, sink) in dests {
            let cursor = match store.get(&spec.name)? {
                Some(c) => c,
                None => {
                    let c = match spec.start {
                        Start::Now => highest,
                        Start::Oldest => (lowest - 1).max(0),
                    };
                    store.set(&spec.name, c)?;
                    c
                }
            };
            out.push(Dest { spec, sink, cursor, failures: 0, not_before: None, last_error: None, delivered: 0 });
        }
        let low = out.iter().map(|d| d.cursor).min().unwrap_or(highest);
        Ok(Exporter { source, store, dests: out, watermark: Watermark::new(low, settings.grace), settings, ahead: Vec::new(), passes: 0 })
    }

    pub async fn pass(&mut self, now: Instant) -> Result<PassReport, String> {
        self.passes += 1;
        let (_, highest) = self.source.bounds().await?;
        self.ahead = self.dests.iter().filter(|d| d.cursor > highest).map(|d| d.spec.name.clone()).collect();
        let ids = self.source.ids_after(self.watermark.safe(), SCAN).await?;
        let safe = self.watermark.observe(&ids, now);
        let mut report = PassReport { watermark: safe, ..PassReport::default() };
        for i in 0..self.dests.len() {
            report.delivered += self.ship(i, safe, now).await?;
        }
        report.failing = self.dests.iter().filter(|d| d.failures > 0).count();
        report.caught_up = report.failing == 0 && self.watermark.waiting_on() == 0 && self.dests.iter().all(|d| d.cursor >= safe);
        self.store.write_status(&self.status(&report))?;
        Ok(report)
    }

    /// One destination's share of a pass; returns the entries delivered. Database errors end the
    /// pass (every destination would hit them); sink failures end only this destination's turn.
    async fn ship(&mut self, i: usize, safe: i64, now: Instant) -> Result<u64, String> {
        if self.dests[i].not_before.map(|t| now < t).unwrap_or(false) {
            return Ok(0);
        }
        let mut delivered = 0;
        for _ in 0..BATCHES_PER_PASS {
            let d = &self.dests[i];
            if d.cursor >= safe {
                break;
            }
            let read: Vec<Entry> = self.source.entries(&d.spec.tenant, d.cursor, safe, self.settings.batch).await?;
            let Some(last) = read.last().map(|e| e.id) else {
                // Nothing of this tenant's up to the watermark.
                self.advance(i, safe)?;
                break;
            };
            let full = read.len() as i64 >= self.settings.batch;
            let wanted: Vec<Entry> = read.into_iter().filter(|e| d.spec.takes(&e.kind)).collect();
            match d.sink.deliver(&d.spec.tenant, &wanted).await {
                Outcome::Delivered => {
                    delivered += wanted.len() as u64;
                    let d = &mut self.dests[i];
                    d.delivered += wanted.len() as u64;
                    d.failures = 0;
                    d.not_before = None;
                    d.last_error = None;
                    self.advance(i, if full { last } else { safe })?;
                    if !full {
                        break;
                    }
                }
                Outcome::Retry { why, after } => {
                    self.fail(i, why, after, now);
                    break;
                }
                Outcome::Rejected { why } => {
                    let max = self.settings.max_backoff;
                    self.fail(i, format!("rejected: {}", why), Some(max), now);
                    break;
                }
            }
        }
        Ok(delivered)
    }

    fn advance(&mut self, i: usize, to: i64) -> Result<(), String> {
        let d = &mut self.dests[i];
        if to > d.cursor {
            self.store.set(&d.spec.name, to)?;
            d.cursor = to;
        }
        Ok(())
    }

    fn fail(&mut self, i: usize, why: String, after: Option<Duration>, now: Instant) {
        let max = self.settings.max_backoff;
        let d = &mut self.dests[i];
        d.failures += 1;
        let wait = after.map(|a| a.min(max)).unwrap_or_else(|| backoff(d.failures, max));
        d.not_before = Some(now + wait);
        eprintln!("gk-audit-export: {}: {} (attempt {}, next in {:?})", d.spec.name, why, d.failures, wait);
        d.last_error = Some(why);
    }

    pub fn status(&self, report: &PassReport) -> serde_json::Value {
        let dests: Vec<serde_json::Value> = self
            .dests
            .iter()
            .map(|d| {
                json!({
                    "name": d.spec.name,
                    "tenant": d.spec.tenant,
                    "to": d.spec.describe(),
                    "cursor": d.cursor,
                    "delivered_since_start": d.delivered,
                    "failures": d.failures,
                    "last_error": d.last_error,
                    "ahead_of_the_table": self.ahead.contains(&d.spec.name),
                })
            })
            .collect();
        json!({
            "at": gk_core::clock::format_rfc3339(gk_core::clock::now()),
            "pass": self.passes,
            "watermark": report.watermark,
            "held_ids": self.watermark.waiting_on(),
            "caught_up": report.caught_up,
            "destinations": dests,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn backoff_doubles_up_to_the_maximum() {
        let max = Duration::from_secs(300);
        assert_eq!(backoff(1, max), Duration::from_secs(1));
        assert_eq!(backoff(2, max), Duration::from_secs(2));
        assert_eq!(backoff(5, max), Duration::from_secs(16));
        assert_eq!(backoff(9, max), Duration::from_secs(256));
        assert_eq!(backoff(10, max), max);
        assert_eq!(backoff(400, max), max);
    }
}
