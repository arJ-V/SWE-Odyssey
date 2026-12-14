"""P4: CSV type detection samples the first rows: a sentinel after the sample fails the read only when
that column is read; a sentinel in a later file turns the column into VARCHAR. (H2-text stays a house
rule regardless.)"""
import tempfile
from pathlib import Path

from _common import Checks, duck, one

c = Checks("P4")
d = Path(tempfile.mkdtemp())
lines = ["id,seats,name"] + [f"{i},{i % 50},n{i}" for i in range(30000)]
lines[25001] = "25000,N/A,n25000"
(d / "big.csv").write_text("\n".join(lines) + "\n")
con = duck()
typ = one(con, f"select typeof(seats) from read_csv('{d}/big.csv') limit 1")
c.check(typ == "BIGINT", f"30,001-line file, 'N/A' on line 25,002: seats sniffed as {typ}")
try:
    n = one(con, f"select count(name) from read_csv('{d}/big.csv')")
    c.check(n == 30000, f"reading only other columns works: count(name) = {n}")
except Exception as e:  # noqa: BLE001
    c.check(False, f"reading other columns failed: {str(e)[:200]}")
try:
    one(con, f"select sum(seats) from read_csv('{d}/big.csv')")
    c.check(False, "reading seats did not fail")
except Exception as e:  # noqa: BLE001
    c.check("N/A" in str(e) or "Could not convert" in str(e), f"reading seats fails: {str(e).splitlines()[0][:160]}")
txt = one(con, f"select typeof(seats) from read_csv('{d}/big.csv', all_varchar=true) limit 1")
c.check(txt == "VARCHAR", f"all_varchar=true: seats is {txt}, every row reads")

(d / "two").mkdir()
(d / "two" / "a.csv").write_text("id,seats\n1,10\n2,12\n")
(d / "two" / "b.csv").write_text("id,seats\n3,-999\n4,N/A\n")
try:
    typ2 = one(con, f"select typeof(seats) from read_csv('{d}/two/*.csv') limit 1")
    vals = con.execute(f"select seats::varchar from read_csv('{d}/two/*.csv') order by id").fetchall()
    c.check(typ2 == "VARCHAR", f"two files, 'N/A' only in the second: seats is {typ2}, values {[v[0] for v in vals]}")
except Exception as e:  # noqa: BLE001
    c.check(False, f"two files: the read failed: {str(e).splitlines()[0][:200]}")
c.done()
