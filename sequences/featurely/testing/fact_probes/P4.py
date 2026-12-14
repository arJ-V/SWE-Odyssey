"""P4: ASOF JOIN takes one inequality plus equalities; a second inequality fails "Multiple ASOF JOIN
inequalities"; ASOF JOIN drops unmatched left rows, ASOF LEFT JOIN keeps them with NULL."""

import duckdb

from _common import Checks, error_of

c = Checks("P4")
con = duckdb.connect()
con.execute("CREATE TABLE labels (id VARCHAR, t TIMESTAMP)")
con.execute("INSERT INTO labels VALUES ('a', '2026-03-02 06:00'), ('b', '2026-03-02 06:00'), ('a', '2026-01-01 00:00')")
con.execute("CREATE TABLE runs (id VARCHAR, as_of TIMESTAMP, v INTEGER)")
con.execute("INSERT INTO runs VALUES ('a', '2026-03-01 00:00', 1), ('a', '2026-03-02 00:00', 2), ('b', '2026-03-01 00:00', 7)")
rows = con.execute("SELECT l.id, l.t, r.v FROM labels l ASOF JOIN runs r ON l.id = r.id AND l.t >= r.as_of "
                   "ORDER BY 1, 2").fetchall()
c.check([(r[0], r[2]) for r in rows] == [("a", 2), ("b", 7)],
        f"ASOF JOIN, one inequality and one equality: {[(r[0], str(r[1]), r[2]) for r in rows]} "
        "(the 2026-01-01 label has no earlier run and is dropped)")
rows = con.execute("SELECT l.id, l.t, r.v FROM labels l ASOF LEFT JOIN runs r ON l.id = r.id AND l.t >= r.as_of "
                   "ORDER BY 1, 2").fetchall()
c.check(len(rows) == 3 and rows[0][2] is None, f"ASOF LEFT JOIN keeps it with NULL: {[(r[0], str(r[1]), r[2]) for r in rows]}")
error = error_of(lambda: con.execute("SELECT * FROM labels l ASOF JOIN runs r ON l.id = r.id AND l.t >= r.as_of "
                                     "AND l.t < r.as_of + INTERVAL 2 DAY").fetchall())
c.check("Multiple ASOF JOIN inequalities" in error, f"a second inequality: {error.splitlines()[0] if error else 'accepted'}")
c.done()
