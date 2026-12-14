"""D21: from 2026-10-12 Siskin gives its largest customers one organization per workspace: numbers above
900000 that match no account, with a daily full directory (org_id, account_number, workspace);
organizations it does not list keep the number rule; a workspace moves to another account, which the
next day's directory shows."""
from _common import Checks, drops, manifest

c = Checks("D21")
con = drops()
m = manifest()["siskin"]
first = con.execute("select min(dt), max(dt), count(distinct dt) from sk_dir").fetchone()
c.check(str(first[0]) == "2026-10-12" and first[2] == 20, f"directory files {first[0]} to {first[1]} ({first[2]})")
cols = [x[0] for x in con.execute("describe select * exclude (dt, filename) from sk_dir").fetchall()]
c.check(cols == ["org_id", "account_number", "workspace"], f"columns: {cols}")
orgs = con.execute("select count(distinct org_id), min(org_id::int) from sk where org_id > 900000").fetchone()
c.check(orgs[0] == 7 and orgs[1] > 900000, f"organizations above 900000: {orgs[0]}")
early = con.execute("select count(*) from sk where org_id > 900000 and epoch_ms(event_ts_ms) < '2026-10-12'").fetchone()[0]
c.check(early == 0, f"none before 2026-10-12 ({early})")
unknown = con.execute("select count(*) from rb where (json->>'account_id') like 'RB-9000%'").fetchone()[0]
c.check(unknown == 0, "no CRM account has those numbers")
moved = con.execute(f"""select dt, account_number from sk_dir where org_id = '{m['moving_org']}' order by dt""").fetchall()
owners = [o for _, o in moved]
switch = next(d for d, o in moved if o != owners[0])
c.check(len(set(owners)) == 2 and str(switch) == m["move_day"], f"organization {m['moving_org']} moves on {switch}")
unlisted = con.execute("select count(distinct org_id) from sk where org_id between 1 and 899999 and org_id::varchar not in "
                       "(select org_id from sk_dir)").fetchone()[0]
c.check(unlisted > 100, f"organizations the directory does not list: {unlisted}")
c.done()
