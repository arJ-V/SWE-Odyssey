"""P5: across CSV files with different headers, columns are matched to the first file by name and
extras dropped; union_by_name=true keeps them."""
import tempfile
from pathlib import Path

from _common import Checks, duck

c = Checks("P5")
d = Path(tempfile.mkdtemp())
(d / "dt=2026-06-01").mkdir()
(d / "dt=2026-06-02").mkdir()
(d / "dt=2026-06-01" / "a.csv").write_text("id,name\n1,x\n")
(d / "dt=2026-06-02" / "b.csv").write_text("id,orig_ref,name\n2,cn_1,y\n")
con = duck()
try:
    rows = con.execute(f"select * from read_csv('{d}/*/*.csv', all_varchar=true) order by id").fetchall()
    cols = [x[0] for x in con.execute(f"describe select * from read_csv('{d}/*/*.csv', all_varchar=true)").fetchall()]
    c.check("orig_ref" not in cols and len(rows) == 2, f"default: columns {cols}, rows {rows}")
    c.note("matched by name: " + str(rows))
except Exception as e:  # noqa: BLE001
    c.check(False, f"default read failed: {str(e).splitlines()[0][:200]}")
rows = con.execute(f"select id, orig_ref, name from read_csv('{d}/*/*.csv', all_varchar=true, union_by_name=true) "
                   "order by id").fetchall()
c.check(rows == [("1", None, "x"), ("2", "cn_1", "y")], f"union_by_name=true: {rows}")
c.done()
