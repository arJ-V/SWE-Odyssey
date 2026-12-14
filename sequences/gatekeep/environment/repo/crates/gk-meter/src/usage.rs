//! A day's usage: the groups of one day's records, classified by the rule and summed per tenant and
//! tier, with what was excluded and why. Every record of the day lands in exactly one place, so
//! `billed + excluded == records` (`DayUsage::balances`), which `gk-meter day` checks before it
//! prints and `export` before it writes.
use crate::day::Day;
use crate::rates::RateCard;
use crate::rule::{classify, Disposition, Group, Reason};
use crate::Accounts;
use std::collections::{BTreeMap, BTreeSet};

/// One tenant's usage of one tier on one day.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Line {
    pub requests: i64,
    /// Units per request at the time of the run (the rate card's).
    pub units_each: u64,
    pub units: i64,
}

#[derive(Debug, Clone, Default)]
pub struct DayUsage {
    pub day: Option<Day>,
    /// (tenant, tier) to usage.
    pub lines: BTreeMap<(String, String), Line>,
    pub excluded: BTreeMap<Reason, i64>,
    /// (caller or "", reason) to records: a tenant's own exclusions (its refusals, its failures).
    pub excluded_by_caller: BTreeMap<(String, Reason), i64>,
    /// Tiers with records that the rate card does not name.
    pub unrated: BTreeSet<String>,
    /// Every record of the day, as counted by the source.
    pub records: i64,
}

impl DayUsage {
    pub fn build(day: Day, groups: &[Group], card: &RateCard, accounts: &Accounts) -> DayUsage {
        let mut u = DayUsage { day: Some(day), ..DayUsage::default() };
        for g in groups {
            u.add(g, card, accounts);
        }
        u
    }

    pub fn add(&mut self, g: &Group, card: &RateCard, accounts: &Accounts) {
        self.records += g.count;
        match classify(g, card, accounts) {
            Disposition::Billed { tenant, tier, units } => {
                let line = self.lines.entry((tenant, tier)).or_default();
                line.requests += g.count;
                line.units_each = units;
                line.units += g.count.saturating_mul(units as i64);
            }
            Disposition::Excluded(reason) => {
                *self.excluded.entry(reason).or_default() += g.count;
                let caller = g.caller.clone().unwrap_or_default();
                *self.excluded_by_caller.entry((caller, reason)).or_default() += g.count;
                if reason == Reason::Unrated {
                    self.unrated.insert(g.tier.clone().unwrap_or_default());
                }
            }
        }
    }

    pub fn billed_requests(&self) -> i64 {
        self.lines.values().map(|l| l.requests).sum()
    }

    pub fn billed_units(&self) -> i64 {
        self.lines.values().map(|l| l.units).sum()
    }

    pub fn excluded_records(&self) -> i64 {
        self.excluded.values().sum()
    }

    pub fn excluded_for(&self, reason: Reason) -> i64 {
        self.excluded.get(&reason).copied().unwrap_or(0)
    }

    /// Every record is either billed or excluded, once.
    pub fn balances(&self) -> bool {
        self.billed_requests() + self.excluded_records() == self.records
    }

    /// Only the given tenant's usage and exclusions (`--tenant`).
    pub fn only(&self, tenant: &str) -> DayUsage {
        let mut u = DayUsage { day: self.day, unrated: self.unrated.clone(), ..DayUsage::default() };
        for ((t, tier), l) in &self.lines {
            if t == tenant {
                u.lines.insert((t.clone(), tier.clone()), *l);
                u.records += l.requests;
            }
        }
        for ((c, reason), n) in &self.excluded_by_caller {
            if c == tenant {
                u.excluded_by_caller.insert((c.clone(), *reason), *n);
                *u.excluded.entry(*reason).or_default() += n;
                u.records += n;
            }
        }
        u
    }

    /// Several days summed into one (`day` is cleared).
    pub fn sum<'a>(days: impl IntoIterator<Item = &'a DayUsage>) -> DayUsage {
        let mut total = DayUsage::default();
        for d in days {
            for (k, l) in &d.lines {
                let t = total.lines.entry(k.clone()).or_default();
                t.requests += l.requests;
                t.units += l.units;
                t.units_each = l.units_each;
            }
            for (k, n) in &d.excluded {
                *total.excluded.entry(*k).or_default() += n;
            }
            for (k, n) in &d.excluded_by_caller {
                *total.excluded_by_caller.entry(k.clone()).or_default() += n;
            }
            total.unrated.extend(d.unrated.iter().cloned());
            total.records += d.records;
        }
        total
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn accounts() -> Accounts {
        let mut a = Accounts::default();
        for (t, p) in [("t-acme", "enterprise"), ("t-birch", "pro"), ("t-platform", "internal")] {
            a.plans.insert(t.into(), p.into());
        }
        a
    }

    fn g(caller: &str, route: &str, tier: &str, status: i32, code: Option<&str>, count: i64) -> Group {
        let o = |s: &str| if s.is_empty() { None } else { Some(s.to_string()) };
        Group { caller: o(caller), route: o(route), tier: o(tier), status, code: code.map(str::to_string), count }
    }

    fn day() -> DayUsage {
        let groups = vec![
            g("t-acme", "orders", "standard", 200, None, 120),
            g("t-acme", "invoices", "standard", 200, None, 30),
            g("t-acme", "orders", "standard", 404, None, 5),
            g("t-acme", "orders", "standard", 403, Some("policy_denied"), 7),
            g("t-acme", "files-bulk", "bulk", 200, None, 2),
            g("t-birch", "catalog", "standard", 200, None, 40),
            g("t-birch", "admin", "admin", 200, None, 3),
            g("t-birch", "orders", "standard", 502, Some("upstream_unavailable"), 1),
            g("t-platform", "orders", "standard", 200, None, 9),
            g("", "", "", 404, Some("route_not_found"), 4),
            g("", "ping", "public", 200, None, 11),
        ];
        DayUsage::build(Day::parse("2026-02-24").unwrap(), &groups, &RateCard::built_in(), &accounts())
    }

    #[test]
    fn a_day_sums_per_tenant_and_tier_and_balances() {
        let u = day();
        assert!(u.balances());
        assert_eq!(u.records, 232);
        assert_eq!(u.lines[&("t-acme".to_string(), "standard".to_string())].requests, 155);
        assert_eq!(u.lines[&("t-acme".to_string(), "bulk".to_string())], Line { requests: 2, units_each: 25, units: 50 });
        assert_eq!(u.lines[&("t-birch".to_string(), "standard".to_string())].units, 40);
        assert_eq!(u.billed_requests(), 197);
        assert_eq!(u.billed_units(), 155 + 50 + 40);
        assert_eq!(u.excluded_for(Reason::Refused), 12);
        assert_eq!(u.excluded_for(Reason::TierNotBilled), 14);
        assert_eq!(u.excluded_for(Reason::Internal), 9);
    }

    #[test]
    fn one_tenant_alone_still_balances() {
        let u = day().only("t-acme");
        assert!(u.balances());
        assert_eq!(u.records, 155 + 2 + 7);
        assert_eq!(u.excluded_for(Reason::Refused), 7);
        assert_eq!(day().only("t-nobody").records, 0);
    }

    #[test]
    fn days_sum_into_a_period() {
        let (a, b) = (day(), day());
        let p = DayUsage::sum([&a, &b]);
        assert_eq!(p.records, 2 * a.records);
        assert_eq!(p.billed_units(), 2 * a.billed_units());
        assert!(p.balances());
        assert_eq!(p.day, None);
    }
}
