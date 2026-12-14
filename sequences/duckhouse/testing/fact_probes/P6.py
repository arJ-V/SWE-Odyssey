"""P6: key=value path segments become typed columns (dt is a DATE) with hive_partitioning, also when the
file is read with all_varchar=true; the house's drop metadata (dh_drop_meta) relies on it."""
import tempfile
from pathlib import Path

from _common import Checks, duck

c = Checks("P6")
d = Path(tempfile.mkdtemp())
(d / "dt=2026-06-01").mkdir()
(d / "dt=2026-06-01" / "b-2026-06-01-01.csv").write_text("id,n\n1,2\n")
con = duck()
for opts, want in (("hive_partitioning=true", "DATE"), ("hive_partitioning=true, all_varchar=true", "DATE"),
                   ("hive_partitioning=false", None)):
    cols = dict(con.execute(f"select column_name, column_type from (describe select * from "
                            f"read_csv('{d}/*/*.csv', {opts}, filename=true))").fetchall())
    c.check(cols.get("dt") == want, f"{opts}: dt is {cols.get('dt')}; columns {cols}")
parquet = d / "p" / "dt=2026-06-02"
parquet.mkdir(parents=True)
con.execute(f"copy (select 1::bigint as org_id) to '{parquet}/part-0.parquet' (format parquet)")
typ = con.execute(f"select typeof(dt) from read_parquet('{d}/p/*/*.parquet', hive_partitioning=true)").fetchone()[0]
c.check(typ == "DATE", f"parquet with hive_partitioning: dt is {typ}")
ndj = d / "j" / "dt=2026-06-03"
ndj.mkdir(parents=True)
(ndj / "accounts.jsonl").write_text('{"a": "1"}\n')
cols = dict(con.execute(f"select column_name, column_type from (describe select * from read_ndjson_objects("
                        f"'{d}/j/*/*.jsonl', hive_partitioning=true, filename=true))").fetchall())
c.check(cols.get("dt") == "DATE" and cols.get("json") == "JSON", f"read_ndjson_objects with hive_partitioning: {cols}")
c.done()
