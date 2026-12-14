"""D2: recorded_at carries +00:00; an immediate change has effective_at = 1900-01-01 00:00:00 and takes
effect at recorded_at; every Tallybird file's exported_at carries +00:00."""
from _common import Checks, drops, manifest

c = Checks("D2")
con = drops()
bad = con.execute("select count(*) from tb_subscription_events where recorded_at not like '%+00:00'").fetchone()[0]
c.check(bad == 0, f"recorded_at without +00:00: {bad}")
n = con.execute("select count(distinct event_id) from tb_subscription_events where effective_at = '1900-01-01 00:00:00'").fetchone()[0]
c.check(n == manifest()["tallybird"]["immediate_events"] == 30, f"immediate changes (effective_at sentinel): {n}")
kinds = con.execute("select distinct event_type from tb_subscription_events where effective_at = '1900-01-01 00:00:00'").fetchall()
c.check(kinds == [("plan_changed",)], f"immediate changes are plan changes: {kinds}")
for feed in ("customers", "invoices", "invoice_lines", "credit_notes", "subscription_events"):
    bad = con.execute(f"select count(*) from tb_{feed} where exported_at not like '%+00:00'").fetchone()[0]
    c.check(bad == 0, f"{feed}: exported_at without +00:00: {bad}")
c.done()
