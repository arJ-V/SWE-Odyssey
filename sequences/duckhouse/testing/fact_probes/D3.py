"""D3: Tallybird's sentinels, including inside time columns: paid_at 1900-01-01 00:00:00 while unpaid;
seats -999 on flat plans; plan_code N/A on cancellations; -999 and N/A on proration and tax lines."""
from _common import Checks, drops

c = Checks("D3")
con = drops()
q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
c.check(q("select count(*) from tb_invoices where paid_at = '1900-01-01 00:00:00' and status in ('open', 'uncollectible', 'void')") > 0,
        "paid_at sentinel on unpaid invoices")
c.check(q("select count(*) from tb_invoices where paid_at = '1900-01-01 00:00:00' and status = 'paid'") == 0, "no paid invoice has the sentinel")
c.check(q("select count(*) from tb_subscription_events where seats = '-999' and plan_code in ('starter', 'enterprise', 'trial', 'internal')") > 0
        and q("select count(*) from tb_subscription_events where seats <> '-999' and plan_code in ('starter', 'enterprise', 'trial', 'internal')") == 0,
        "seats = -999 on every flat-plan event")
c.check(q("select count(*) from tb_subscription_events where event_type = 'canceled' and plan_code <> 'N/A'") == 0
        and q("select count(*) from tb_subscription_events where event_type = 'canceled'") > 0, "plan_code N/A on cancellations")
c.check(q("select count(*) from tb_invoice_lines where kind in ('proration', 'tax') and (quantity <> '-999' or unit_amount_minor <> '-999' or plan_code <> 'N/A')") == 0
        and q("select count(*) from tb_invoice_lines where kind = 'tax'") > 0, "-999 and N/A on proration and tax lines")
c.done()
