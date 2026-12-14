"""D5: subscription events: plan changes (some backdated: effective before recorded), corrections (the
same event_id under a higher _revision), withdrawals (status voided), trial and internal plans."""
from _common import DUBLIN, Checks, drops, manifest

c = Checks("D5")
con = drops()
m = manifest()["tallybird"]
q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
c.check(q("select count(distinct event_id) from tb_subscription_events where _revision = '2' and status = 'ok'") == m["corrected_events"] == 40,
        "40 corrected events")
c.check(q("select count(distinct event_id) from tb_subscription_events where status = 'voided'") == m["withdrawn_events"] == 10,
        "10 withdrawn events")
c.check(q(f"""select count(*) from tb_subscription_events where event_type = 'plan_changed' and effective_at <> '1900-01-01 00:00:00'
              and {DUBLIN.format('effective_at')} < cast(recorded_at as timestamptz) - interval 1 day""") > 10, "backdated plan changes")
plans = {r[0] for r in con.execute("select distinct plan_code from tb_subscription_events").fetchall()}
c.check({"trial", "internal", "starter", "team", "business", "enterprise"} <= plans, f"plans: {sorted(plans)}")
n = q("select count(*) from (select distinct event_id, _revision from tb_subscription_events)")
c.check(500 <= n <= 800, f"subscription event rows (one per id and revision): {n}")
c.done()
