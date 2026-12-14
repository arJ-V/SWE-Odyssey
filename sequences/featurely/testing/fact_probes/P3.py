"""P3: comparing a TIMESTAMP column with a TIMESTAMP WITH TIME ZONE value casts the column through
the session zone. A naive column holding UTC wall times, compared with an aware Python datetime
bound as a parameter, gives a different answer under America/Chicago than under UTC; a naive
parameter compares as is."""

import datetime as dt

import duckdb

from _common import Checks

c = Checks("P3")
aware = dt.datetime(2026, 3, 2, 3, 0, tzinfo=dt.timezone.utc)
naive = dt.datetime(2026, 3, 2, 3, 0)
for zone, expected_aware in (("America/Chicago", 0), ("UTC", 1)):
    con = duckdb.connect()
    con.execute(f"SET TimeZone = '{zone}'")
    con.execute("CREATE TABLE t (ts TIMESTAMP)")
    con.execute("INSERT INTO t VALUES (TIMESTAMP '2026-03-02 02:00:00')")   # 02:00Z, stored naive
    kind = con.execute("SELECT typeof(?)", [aware]).fetchone()[0]
    c.check(kind == "TIMESTAMP WITH TIME ZONE", f"{zone}: an aware datetime binds as {kind}")
    n_aware = con.execute("SELECT count(*) FROM t WHERE ts < ?", [aware]).fetchone()[0]
    n_naive = con.execute("SELECT count(*) FROM t WHERE ts < ?", [naive]).fetchone()[0]
    c.check(n_aware == expected_aware,
            f"{zone}: 02:00 (naive) < 03:00Z (aware) is {'true' if n_aware else 'false'}"
            + (" (the column was read as Chicago time, 08:00Z)" if zone != "UTC" else ""))
    c.check(n_naive == 1, f"{zone}: 02:00 (naive) < 03:00 (naive) is {'true' if n_naive else 'false'}")
    con.close()
c.done()
