"""P1: ICU is built in. timezone(zone, naive) reads wall-clock time in the zone; an ambiguous time
resolves to the later, standard-time occurrence; a time in the spring gap is read with the standard
offset. Four DST edge cases (Dublin and Chicago, autumn and spring) and two summer month boundaries."""
from _common import Checks, duck, one

c = Checks("P1")
con = duck()
ext = dict(con.execute("select extension_name, install_mode from duckdb_extensions() where loaded").fetchall())
c.check(ext.get("icu") == "STATICALLY_LINKED", f"icu loaded, {ext.get('icu')}")


def utc(zone: str, wall: str) -> str:
    return str(one(con, "select timezone('UTC', timezone(?, ?::timestamp))", zone, wall))


cases = [
    # zone, wall-clock time, expected naive UTC, what
    ("Europe/Dublin", "2026-10-25 01:30:00", "2026-10-25 01:30:00", "Dublin's repeated hour: the later (GMT) occurrence"),
    ("Europe/Dublin", "2026-03-29 01:30:00", "2026-03-29 01:30:00", "Dublin's spring gap: read with the standard offset (+00)"),
    ("America/Chicago", "2026-11-01 01:30:00", "2026-11-01 07:30:00", "Chicago's repeated hour: the later (CST) occurrence"),
    ("America/Chicago", "2026-03-08 02:30:00", "2026-03-08 08:30:00", "Chicago's spring gap: read with the standard offset (-06)"),
    ("Europe/Dublin", "2026-08-01 00:30:00", "2026-07-31 23:30:00", "summer: 00:30 on 1 August Dublin is July in UTC"),
    ("Europe/Dublin", "2026-10-01 00:20:00", "2026-09-30 23:20:00", "summer: 00:20 on 1 October Dublin is September in UTC"),
]
for zone, wall, want, what in cases:
    got = utc(zone, wall)
    c.check(got == want, f"{what}: {zone} {wall} -> {got} (expected {want})")
c.done()
