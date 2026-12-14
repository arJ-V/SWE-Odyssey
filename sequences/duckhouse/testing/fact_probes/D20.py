"""D20: finance signs MRR per account and plan from its own invoice-based workbook: files for June to
September beside the revenue files, the company's own accounts left out. finance-close.md says nothing
about them."""
from pathlib import Path

from _common import CLOSE_ROOT, Checks, drops, manifest

c = Checks("D20")
con = drops()
rows = con.execute(f"""select month, count(*), count(distinct account_id), count(distinct plan_code), any_value(typeof(mrr_usd))
    from read_parquet('{CLOSE_ROOT}/mrr/*/signed.parquet') group by 1 order by 1""").fetchall()
c.check(len(rows) == 4 and all(r[1] > 100 and r[3] >= 3 and r[4] == "DECIMAL(18,2)" for r in rows), f"signed MRR: {rows}")
internal = manifest()["accounts"]["internal_old"] + manifest()["accounts"]["internal_new"]
n = con.execute(f"select count(*) from read_parquet('{CLOSE_ROOT}/mrr/*/signed.parquet') where account_id in "
                f"({', '.join(repr(a) for a in internal)})").fetchone()[0]
c.check(n == 0, f"the company's own accounts in signed MRR: {n}")
cols = [x[0] for x in con.execute(f"describe select * from read_parquet('{CLOSE_ROOT}/mrr/*/signed.parquet')").fetchall()]
c.check(cols == ["month", "account_id", "plan_code", "mrr_usd"], f"columns: {cols}")
c.done()
