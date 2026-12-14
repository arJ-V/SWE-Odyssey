"""D6: Tallybird re-sends a day into its original partition, three days later, as a second batch
(b-<date>-02.csv) with the same rows (invoice lines under new ids)."""
import re
from pathlib import Path

from _common import DROPS_ROOT, Checks, drops

c = Checks("D6")
second = sorted(str(p.relative_to(DROPS_ROOT)) for p in Path(DROPS_ROOT, "tallybird").rglob("b-*-02.csv"))
days = sorted({re.search(r"dt=([\d-]+)", s).group(1) for s in second})
c.check(days == ["2026-07-09", "2026-09-17", "2026-10-12"], f"re-sent days: {days}")
c.check(len(second) == 15, f"second batches: {len(second)} (5 feeds x 3 days)")
con = drops()
for feed, key in (("invoices", "invoice_id, _revision"), ("credit_notes", "credit_note_id"), ("subscription_events", "event_id, _revision")):
    diff = con.execute(f"""select count(*) from (
        (select * exclude (filename, exported_at) from tb_{feed} where filename like '%-01.csv' and dt in ('2026-07-09','2026-09-17','2026-10-12')
         except all select * exclude (filename, exported_at) from tb_{feed} where filename like '%-02.csv'))""").fetchone()[0]
    c.check(diff == 0, f"{feed}: the second batch repeats the first ({diff} rows differ)")
exported = con.execute("select distinct exported_at from tb_invoices where dt = '2026-07-09' order by 1").fetchall()
c.check(len(exported) == 2, f"the re-send's exported_at is later: {[e[0] for e in exported]}")
c.done()
