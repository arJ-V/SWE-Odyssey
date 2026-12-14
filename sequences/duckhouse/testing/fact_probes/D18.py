"""D18: finance's signed revenue: one file per closed month (June to September, closed on 2026-07-03,
08-05, 09-03 and 10-05), per account including UNMAPPED, in decimal(18,2); what the base logic gave at
each close, adjustments booked into the month included (testing/base_probe shows the base reconciling
against them). Late invoices land after every close, so each close booked some."""
import json
from pathlib import Path

from _common import CLOSE_ROOT, Checks, drops, manifest

c = Checks("D18")
con = drops()
cal = con.execute(f"select month, closed_on from read_csv('{CLOSE_ROOT}/calendar.csv', all_varchar=true) order by 1").fetchall()
c.check(cal == [("2026-06-01", "2026-07-03"), ("2026-07-01", "2026-08-05"), ("2026-08-01", "2026-09-03"), ("2026-09-01", "2026-10-05")],
        f"calendar: {cal}")
rows = con.execute(f"""select month, count(*), count(*) filter (where account_id = 'UNMAPPED'), any_value(typeof(net_revenue_usd))
    from read_parquet('{CLOSE_ROOT}/net_revenue/*/signed.parquet') group by 1 order by 1""").fetchall()
c.check(len(rows) == 4 and all(r[1] > 100 and r[2] == 1 and r[3] == "DECIMAL(18,2)" for r in rows), f"signed revenue: {rows}")
late = manifest()["tallybird"]["late_invoices"]
months = con.execute(f"""select distinct date_trunc('month', timezone('UTC', timezone('Europe/Dublin', strptime(issued_at, '%Y-%m-%d %H:%M:%S'))))::date
    from tb_invoices where invoice_id in ({', '.join(repr(i) for i in late)})""").fetchall()
c.check(len(months) == 4, f"late invoices (first delivered after their month's close) in {sorted(str(m[0]) for m in months)}")
c.done()
