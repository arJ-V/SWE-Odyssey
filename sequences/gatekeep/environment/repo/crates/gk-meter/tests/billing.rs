//! The billing rule end to end, on records shaped like the gateway writes them: grouped the way
//! `source::load_day` groups them, counted into a day, written to the finance file and read back.
//! These pin ADR 0012's promises to tenants: what the gateway refused is never on an invoice, the
//! tier on the record prices it, and the caller pays.
use gk_meter::csv;
use gk_meter::day::Day;
use gk_meter::rates::RateCard;
use gk_meter::rule::{Group, Reason};
use gk_meter::usage::DayUsage;
use gk_meter::Accounts;
use std::collections::BTreeMap;

/// One access record, as the columns the meter reads.
#[derive(Clone)]
struct Rec<'a> {
    actor_tenant: Option<&'a str>,
    route: Option<&'a str>,
    tier: Option<&'a str>,
    status: i32,
    code: Option<&'a str>,
}

/// What `GROUP BY actor_tenant, route, tier, status, code` does to a day of records.
fn group(records: &[Rec]) -> Vec<Group> {
    let mut m: BTreeMap<(Option<String>, Option<String>, Option<String>, i32, Option<String>), i64> = BTreeMap::new();
    for r in records {
        let k = (r.actor_tenant.map(str::to_string), r.route.map(str::to_string), r.tier.map(str::to_string), r.status, r.code.map(str::to_string));
        *m.entry(k).or_default() += 1;
    }
    m.into_iter().map(|((caller, route, tier, status, code), count)| Group { caller, route, tier, status, code, count }).collect()
}

fn accounts() -> Accounts {
    let mut a = Accounts::default();
    for (t, p) in [("t-acme", "enterprise"), ("t-birch", "pro"), ("t-cobalt", "basic"), ("t-platform", "internal")] {
        a.plans.insert(t.into(), p.into());
    }
    a.billing.entry("t-birch".into()).or_default().insert("currency".into(), "GBP".into());
    a
}

fn served(t: &'static str, route: &'static str, tier: &'static str) -> Rec<'static> {
    Rec { actor_tenant: Some(t), route: Some(route), tier: Some(tier), status: 200, code: None }
}

fn refused(t: &'static str, route: &'static str, tier: &'static str, status: i32, code: &'static str) -> Rec<'static> {
    Rec { actor_tenant: Some(t), route: Some(route), tier: Some(tier), status, code: Some(code) }
}

fn day_of(records: &[Rec]) -> DayUsage {
    DayUsage::build(Day::parse("2026-02-24").unwrap(), &group(records), &RateCard::built_in(), &accounts())
}

fn requests(u: &DayUsage, tenant: &str, tier: &str) -> i64 {
    u.lines.get(&(tenant.to_string(), tier.to_string())).map(|l| l.requests).unwrap_or(0)
}

#[test]
fn refusals_of_every_kind_are_never_billed() {
    let mut recs = vec![served("t-acme", "orders", "standard"); 50];
    recs.extend((0..10).map(|_| refused("t-acme", "orders", "standard", 403, "policy_denied")));
    recs.extend((0..10).map(|_| refused("t-acme", "admin", "admin", 429, "admin_window_exceeded")));
    recs.extend((0..10).map(|_| refused("t-acme", "orders", "standard", 401, "token_expired")));
    // A refusal whose code the meter has never seen: a limit the gateway gains in a later release.
    recs.extend((0..10).map(|_| refused("t-acme", "orders", "standard", 429, "some_future_limit")));
    let u = day_of(&recs);
    assert_eq!(requests(&u, "t-acme", "standard"), 50);
    assert_eq!(u.excluded_for(Reason::Refused), 40);
    assert!(u.balances());
}

#[test]
fn a_bulk_request_is_priced_by_the_tier_on_its_record() {
    // The path is not read: whatever the request looked like, the gateway matched a bulk route and
    // wrote its tier, and that is what the tenant agreed to pay for.
    let recs = vec![served("t-birch", "files-bulk", "bulk"), served("t-birch", "orders-bulk", "bulk"), served("t-birch", "files", "standard")];
    let u = day_of(&recs);
    assert_eq!(requests(&u, "t-birch", "bulk"), 2);
    assert_eq!(u.lines[&("t-birch".to_string(), "bulk".to_string())].units, 50);
    assert_eq!(requests(&u, "t-birch", "standard"), 1);
}

#[test]
fn the_caller_pays_not_the_tenant_whose_data_was_read() {
    // t-acme's partner credential reading t-birch's catalog is t-acme's usage; the record's
    // `tenant` column (t-birch) is not read by the meter at all.
    let recs = vec![served("t-acme", "catalog", "standard"), served("t-acme", "catalog", "standard")];
    let u = day_of(&recs);
    assert_eq!(requests(&u, "t-acme", "standard"), 2);
    assert_eq!(requests(&u, "t-birch", "standard"), 0);
}

#[test]
fn the_finance_file_round_trips_and_sums_to_the_day() {
    let mut recs = vec![served("t-acme", "orders", "standard"); 7];
    recs.extend(vec![served("t-birch", "invoices", "standard"); 3]);
    recs.push(served("t-cobalt", "invoices-export", "bulk"));
    recs.push(refused("t-cobalt", "orders", "standard", 403, "scope_missing"));
    let u = day_of(&recs);
    let text = csv::usage(&[u.clone()], &accounts());
    let rows: Vec<Vec<String>> = text.split_terminator("\r\n").map(|l| l.split(',').map(str::to_string).collect()).collect();
    assert_eq!(rows[0], csv::USAGE_HEADER.to_vec());
    let body = &rows[1..];
    assert_eq!(body.len(), 3);
    let requests: i64 = body.iter().map(|r| r[5].parse::<i64>().unwrap()).sum();
    let units: i64 = body.iter().map(|r| r[7].parse::<i64>().unwrap()).sum();
    assert_eq!((requests, units), (u.billed_requests(), u.billed_units()));
    assert_eq!(body[1], vec!["2026-02-24", "t-birch", "pro", "GBP", "standard", "3", "1", "3"]);
    assert_eq!(body[2][2..5], ["basic".to_string(), "".to_string(), "bulk".to_string()]);
    assert!(csv::exclusions(&[u]).contains("\r\n2026-02-24,t-cobalt,refused,1\r\n"));
}

