"""D13: Siskin delivers Parquet (org_id, event_id and event_ts_ms INT64), two files a day; event_ts_ms is
epoch milliseconds; org_id is the CRM account number without prefix or padding; 0 is an anonymous
visitor."""
from pathlib import Path

from _common import DROPS_ROOT, Checks, drops

c = Checks("D13")
con = drops()
types = dict(con.execute("select column_name, column_type from (describe select * from sk)").fetchall())
c.check(types.get("org_id") == "BIGINT" and types.get("event_id") == "BIGINT" and types.get("event_ts_ms") == "BIGINT",
        f"INT64 columns: {types}")
per_day = {len(list(d.glob('*.parquet'))) for d in Path(DROPS_ROOT, "siskin", "events").iterdir()}
c.check(per_day == {2}, f"files per day: {per_day}")
rng = con.execute("select min(epoch_ms(event_ts_ms)), max(epoch_ms(event_ts_ms)) from sk").fetchone()
c.check(str(rng[0]) >= "2026-06-01" and str(rng[1]) < "2026-11-01", f"epoch milliseconds: {rng[0]} to {rng[1]}")
matched = con.execute("""select count(distinct org_id) filter (where 'RB-' || lpad(org_id::varchar, 6, '0') in
        (select json->>'account_id' from rb)), count(distinct org_id) filter (where org_id between 1 and 899999) from sk""").fetchone()
c.check(matched[0] == matched[1], f"organizations below 900000 that are CRM account numbers: {matched[0]} of {matched[1]}")
anon = con.execute("select count(*), count(distinct user_email) from sk where org_id = 0").fetchone()
c.check(anon[0] > 0, f"anonymous visitors (org 0): {anon[0]} events")
c.done()
