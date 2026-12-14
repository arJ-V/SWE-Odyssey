"""D11: the company's own accounts are is_test = 'Y' until the 2026-09-14 file; from the 2026-09-15 file
the CRM marks them segment = 'Internal' and leaves is_test empty, for existing and new ones alike."""
from _common import Checks, drops, manifest

c = Checks("D11")
con = drops()
m = manifest()["accounts"]
old, new = m["internal_old"], m["internal_new"]
q = lambda sql: con.execute(sql).fetchall()  # noqa: E731
before = q("select count(distinct json->>'account_id') from rb where dt = '2026-09-14' and (json->>'is_test') = 'Y'")[0][0]
after = q("select count(distinct json->>'account_id') from rb where dt = '2026-09-15' and (json->>'is_test') = 'Y'")[0][0]
c.check(before == 8 and after == 0, f"is_test = 'Y': {before} in the 09-14 file, {after} in the 09-15 file")
seg_before = q("select count(*) from rb where dt <= '2026-09-14' and (json->>'segment') = 'Internal'")[0][0]
seg_after = q(f"select count(distinct json->>'account_id') from rb where dt = '2026-10-31' and (json->>'segment') = 'Internal'")[0][0]
c.check(seg_before == 0 and seg_after == 14, f"segment = 'Internal': none before 09-15, {seg_after} accounts in the last file")
first = q(f"select min(dt) from rb where (json->>'account_id') in ({', '.join(repr(a) for a in new)})")[0][0]
c.check(str(first) >= "2026-09-16", f"the six new internal accounts first appear on {first}")
demos = q(f"""select count(distinct json->>'billing_ref') from rb where (json->>'account_id') in ({', '.join(repr(a) for a in m['sales_demos'])})
             and (json->>'billing_ref') <> 'N/A'""")[0][0]
c.check(demos == 2, f"two sales demos hold Tallybird customers: {demos}")
c.done()
