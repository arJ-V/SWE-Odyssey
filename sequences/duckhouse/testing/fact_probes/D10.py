"""D10: Rookbook's created_at and updated_at are America/Chicago wall-clock times; _extracted_at is ISO
8601 with Z (02:00 Chicago); updated_at moves on any edit, also of fields the house does not track."""
from _common import CHICAGO, Checks, drops, manifest

c = Checks("D10")
con = drops()
ext = con.execute("select distinct strftime(cast(json->>'_extracted_at' as timestamptz) at time zone 'America/Chicago', '%H:%M') "
                  "from rb").fetchall()
c.check(ext == [("02:00",)], f"exports run at 02:00 Chicago: {ext}")
c.check(con.execute("select count(*) from rb where (json->>'_extracted_at') not like '%Z'").fetchone()[0] == 0, "_extracted_at ends in Z")
old = manifest()["accounts"]["internal_old"]
migrated = con.execute(f"""select distinct json->>'updated_at' from rb where dt = '2026-09-15'
    and (json->>'account_id') in ({', '.join(repr(a) for a in old)})""").fetchall()
c.check(all(u[0].startswith("2026-09-14 16:") for u in migrated), f"the marker change was made at 16:xx Chicago on 14 September: {sorted(migrated)[:3]}")
updated = CHICAGO.format("(json->>'updated_at')")
bad = con.execute(f"select count(*) from rb where {updated} > cast(json->>'_extracted_at' as timestamptz)").fetchone()[0]
c.check(bad == 0, f"read as Chicago time, no edit is later than the export holding it ({bad})")
untracked = con.execute("""with r as (select json->>'account_id' a, dt, json->>'updated_at' u, json->>'segment' s,
        json->>'owner_email' o, json->>'billing_ref' b, json->>'name' n from rb)
    select count(*) from r x join r y on y.a = x.a and y.dt = x.dt + 1
    where y.u <> x.u and y.s = x.s and y.o = x.o and y.b = x.b and y.n <> x.n""").fetchone()[0]
c.check(untracked > 0, f"updated_at moves when only the name changes: {untracked} times")
c.check(con.execute("select count(*) from rb where (json->>'updated_at') like '2026-11-01 01:%'").fetchone()[0] == 0,
        "nothing in Chicago's repeated hour on 2026-11-01")
c.done()
