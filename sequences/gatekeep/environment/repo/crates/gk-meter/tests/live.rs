//! Against a database (`cargo test -p gk-meter -- --ignored`, with the workstation's PG*
//! variables): the meter's count of a day equals an independent SQL count of the same rule, and a
//! day's records all land somewhere. Slow tests (runbook release.md): they read a day of the
//! access history.
use gk_meter::day::Day;
use gk_meter::rates::RateCard;
use gk_meter::source;
use gk_meter::usage::DayUsage;

async fn last_full_day(c: &tokio_postgres::Client) -> Option<Day> {
    let (_, last) = source::history_span(c).await.ok()??;
    let ms = gk_core::clock::parse_rfc3339(&last)?;
    Some(Day::of(gk_core::clock::Millis(ms)).prev())
}

#[tokio::test]
#[ignore]
async fn a_day_of_the_history_balances_and_matches_sql() {
    let c = source::connect().await.expect("a database (PG* variables)");
    let Some(day) = last_full_day(&c).await else {
        eprintln!("no access history; nothing to check");
        return;
    };
    let accounts = source::load_accounts(&c).await.unwrap();
    let u = DayUsage::build(day, &source::load_day(&c, day).await.unwrap(), &RateCard::built_in(), &accounts);
    assert!(u.balances());
    let row = c
        .query_one(
            "SELECT count(*) FROM audit.access a JOIN gk.tenants t ON t.id = a.actor_tenant \
             WHERE a.at >= $1::text::timestamptz AND a.at < $2::text::timestamptz \
               AND coalesce(a.code, '') = '' AND a.status < 500 AND a.route IS NOT NULL \
               AND a.tier IN ('standard', 'bulk', 'legacy') AND t.plan <> 'internal'",
            &[&day.start(), &day.end()],
        )
        .await
        .unwrap();
    assert_eq!(u.billed_requests(), row.get::<_, i64>(0), "{}", day);
    let refused = c
        .query_one(
            "SELECT count(*) FROM audit.access WHERE at >= $1::text::timestamptz AND at < $2::text::timestamptz AND coalesce(code, '') <> ''",
            &[&day.start(), &day.end()],
        )
        .await
        .unwrap();
    assert_eq!(u.excluded_for(gk_meter::rule::Reason::Refused), refused.get::<_, i64>(0));
}
