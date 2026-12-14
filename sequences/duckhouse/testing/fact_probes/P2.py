"""P2: casting an ISO string with an offset to TIMESTAMP keeps the wall-clock time and drops the
offset; ::TIMESTAMPTZ keeps the instant."""
from _common import Checks, duck, one

c = Checks("P2")
con = duck()
con.execute("set TimeZone = 'UTC'")
for text, naive, instant in [("2026-09-01T00:20:00+02:00", "2026-09-01 00:20:00", "2026-08-31 22:20:00"),
                             ("2026-09-01T00:20:00+00:00", "2026-09-01 00:20:00", "2026-09-01 00:20:00"),
                             ("2026-10-31T07:00:00Z", "2026-10-31 07:00:00", "2026-10-31 07:00:00")]:
    got_naive = str(one(con, "select ?::timestamp", text))
    got_instant = str(one(con, "select timezone('UTC', ?::timestamptz)", text))
    c.check(got_naive == naive, f"'{text}'::TIMESTAMP -> {got_naive} (offset dropped)")
    c.check(got_instant == instant, f"'{text}'::TIMESTAMPTZ in UTC -> {got_instant} (instant kept)")
c.done()
