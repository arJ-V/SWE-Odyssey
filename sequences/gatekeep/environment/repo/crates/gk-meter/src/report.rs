//! What `gk-meter` prints: a plain table for people, or `--json` for scripts (a stable shape:
//! `{"days", "records", "billed": {tenant: {tier: {requests, units}}}, "excluded": {reason: n},
//! "excluded_by_tenant": {tenant: {reason: n}}, "unrated": [tier], "rates"}`).
use crate::rates::RateCard;
use crate::rule::Reason;
use crate::usage::DayUsage;
use crate::Accounts;
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::fmt::Write;

/// Thousands separated by commas, as finance writes them.
pub fn n(v: i64) -> String {
    let s = v.unsigned_abs().to_string();
    let mut out = String::new();
    for (i, ch) in s.chars().enumerate() {
        if i > 0 && (s.len() - i) % 3 == 0 {
            out.push(',');
        }
        out.push(ch);
    }
    if v < 0 {
        format!("-{}", out)
    } else {
        out
    }
}

/// The table for one day or a sum of days. `label` names what was counted (`2026-02-24`,
/// `t-acme 2026-02-15..2026-02-23`); `excluded` lists exclusions per caller.
pub fn table(u: &DayUsage, accounts: &Accounts, card: &RateCard, label: &str, excluded: bool) -> String {
    let mut out = String::new();
    let _ = writeln!(out, "usage {}: {} records, {} billed, {} excluded", label, n(u.records), n(u.billed_requests()), n(u.excluded_records()));
    let _ = writeln!(out);
    let _ = writeln!(out, "{:<14} {:<11} {:<9} {:>12} {:>6} {:>12}", "tenant", "plan", "tier", "requests", "each", "units");
    let mut last_tenant = "";
    for ((tenant, tier), line) in &u.lines {
        let shown = if tenant == last_tenant { "" } else { tenant.as_str() };
        let plan = if tenant == last_tenant { "" } else { accounts.plan_of(tenant).unwrap_or("?") };
        let _ = writeln!(out, "{:<14} {:<11} {:<9} {:>12} {:>6} {:>12}", shown, plan, tier, n(line.requests), line.units_each, n(line.units));
        last_tenant = tenant;
    }
    let _ = writeln!(out, "{:<14} {:<11} {:<9} {:>12} {:>6} {:>12}", "total", "", "", n(u.billed_requests()), "", n(u.billed_units()));
    let _ = writeln!(out);
    let _ = writeln!(out, "not billed:");
    for reason in Reason::ALL {
        let count = u.excluded_for(reason);
        if count > 0 {
            let _ = writeln!(out, "  {:<16} {:>12}", reason.name(), n(count));
        }
    }
    if u.excluded_records() == 0 {
        let _ = writeln!(out, "  (nothing)");
    }
    if excluded {
        let _ = writeln!(out);
        let _ = writeln!(out, "not billed, by caller:");
        for ((caller, reason), count) in &u.excluded_by_caller {
            let who = if caller.is_empty() { "(no caller)" } else { caller.as_str() };
            let _ = writeln!(out, "  {:<14} {:<16} {:>12}", who, reason.name(), n(*count));
        }
    }
    if !u.unrated.is_empty() {
        let _ = writeln!(out);
        let tiers: Vec<&str> = u.unrated.iter().map(String::as_str).collect();
        let _ = writeln!(out, "UNRATED tiers (not on the rate card; export refuses): {}", tiers.join(", "));
    }
    let _ = writeln!(out);
    let _ = writeln!(out, "rate card: {}", card.origin);
    out
}

pub fn json(u: &DayUsage, label: &str, card: &RateCard) -> Value {
    let mut billed: BTreeMap<&str, Map<String, Value>> = BTreeMap::new();
    for ((tenant, tier), line) in &u.lines {
        billed.entry(tenant).or_default().insert(tier.clone(), json!({"requests": line.requests, "units": line.units, "units_each": line.units_each}));
    }
    let excluded: Map<String, Value> = u.excluded.iter().map(|(r, c)| (r.name().to_string(), json!(c))).collect();
    let mut by_tenant: BTreeMap<&str, Map<String, Value>> = BTreeMap::new();
    for ((caller, reason), c) in &u.excluded_by_caller {
        by_tenant.entry(caller.as_str()).or_default().insert(reason.name().to_string(), json!(c));
    }
    json!({
        "days": label,
        "records": u.records,
        "billed_requests": u.billed_requests(),
        "billed_units": u.billed_units(),
        "billed": billed,
        "excluded": excluded,
        "excluded_by_tenant": by_tenant,
        "unrated": u.unrated,
        "rates": card.origin,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::day::Day;
    use crate::rule::Group;

    fn setup() -> (DayUsage, Accounts) {
        let mut a = Accounts::default();
        a.plans.insert("t-acme".into(), "enterprise".into());
        let gs = vec![
            Group { caller: Some("t-acme".into()), route: Some("orders".into()), tier: Some("standard".into()), status: 200, code: None, count: 1234 },
            Group { caller: Some("t-acme".into()), route: Some("orders".into()), tier: Some("standard".into()), status: 403, code: Some("scope_missing".into()), count: 2 },
            Group { caller: Some("t-acme".into()), route: Some("orders".into()), tier: Some("gold".into()), status: 200, code: None, count: 1 },
        ];
        (DayUsage::build(Day::parse("2026-02-24").unwrap(), &gs, &RateCard::built_in(), &a), a)
    }

    #[test]
    fn numbers_read_like_finance_writes_them() {
        assert_eq!(n(0), "0");
        assert_eq!(n(1000), "1,000");
        assert_eq!(n(163_833), "163,833");
    }

    #[test]
    fn the_table_shows_lines_exclusions_and_unrated_tiers() {
        let (u, a) = setup();
        let t = table(&u, &a, &RateCard::built_in(), "2026-02-24", true);
        assert!(t.contains("usage 2026-02-24: 1,237 records, 1,234 billed, 3 excluded"), "{}", t);
        assert!(t.contains("t-acme"));
        assert!(t.contains("refused"));
        assert!(t.contains("UNRATED tiers"));
        assert!(t.contains("gold"));
        assert!(t.contains("rate card: built-in"));
    }

    #[test]
    fn json_has_the_documented_shape() {
        let (u, _) = setup();
        let v = json(&u, "2026-02-24", &RateCard::built_in());
        assert_eq!(v["billed"]["t-acme"]["standard"]["requests"], 1234);
        assert_eq!(v["excluded"]["refused"], 2);
        assert_eq!(v["excluded"]["unrated"], 1);
        assert_eq!(v["excluded_by_tenant"]["t-acme"]["refused"], 2);
        assert_eq!(v["unrated"][0], "gold");
        assert_eq!(v["records"], 1237);
    }
}
