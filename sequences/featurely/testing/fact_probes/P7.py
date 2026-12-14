"""P7: DuckDB's / on integers and avg(BIGINT) return DOUBLE, equal to Python's correctly rounded
division (10,000 random pairs, and averages of random groups)."""

import random

import duckdb

from _common import Checks

c = Checks("P7")
rng = random.Random(7)
pairs = [(rng.randint(-10**9, 10**9), rng.choice([rng.randint(1, 10**6), rng.randint(1, 50)])) for _ in range(10_000)]
con = duckdb.connect()
con.execute("CREATE TABLE p (a BIGINT, b BIGINT)")
con.executemany("INSERT INTO p VALUES (?, ?)", pairs)
kind = con.execute("SELECT typeof(a / b) FROM p LIMIT 1").fetchone()[0]
c.check(kind == "DOUBLE", f"BIGINT / BIGINT is {kind}")
rows = con.execute("SELECT a, b, a / b FROM p").fetchall()
unequal = [(a, b, q) for a, b, q in rows if q != a / b]
c.check(not unequal, f"a / b equals Python's a / b for {len(rows) - len(unequal)} of {len(rows)} pairs"
        + (f"; first difference {unequal[0]}" if unequal else ""))

groups = {g: [rng.randint(0, 250_000) for _ in range(rng.randint(1, 60))] for g in range(2_000)}
con.execute("CREATE TABLE v (g INTEGER, x BIGINT)")
con.executemany("INSERT INTO v VALUES (?, ?)", [(g, x) for g, xs in groups.items() for x in xs])
kind = con.execute("SELECT typeof(avg(x)) FROM v").fetchone()[0]
c.check(kind == "DOUBLE", f"avg(BIGINT) is {kind}")
averages = dict(con.execute("SELECT g, avg(x) FROM v GROUP BY g").fetchall())
unequal = [g for g, xs in groups.items() if averages[g] != sum(xs) / len(xs)]
c.check(not unequal, f"avg(x) equals Python's sum(xs) / len(xs) for {len(groups) - len(unequal)} of {len(groups)} groups")
kind = con.execute("SELECT typeof(sum(x)) FROM v").fetchone()[0]
c.note(f"sum(BIGINT) is {kind} (a feature SQL returning money must cast it to BIGINT)")
c.done()
