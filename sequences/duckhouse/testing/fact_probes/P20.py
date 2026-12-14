"""P20: dbt-duckdb fills {name} in external_location with format_map, so any other brace
(columns={'a': 'VARCHAR'}) fails with a KeyError; read_ndjson_objects returns a JSON column whose ->>
fields are text."""
import tempfile
from pathlib import Path

from _common import Checks, DbtProject, duck, one

c = Checks("P20")
root = Path(tempfile.mkdtemp())
(root / "feed.csv").write_text("a\n1\n")
(root / "feed.jsonl").write_text('{"account_id": "RB-000101", "n": 3, "is_test": "Y"}\n')
SRC = """\
sources:
  - name: v
    tables:
      - name: feed
        config:
          meta:
            external_location: "read_csv('ROOT/{name}.csv', columns={'a': 'VARCHAR'})"
"""
p = DbtProject({"models/src.yml": SRC.replace("ROOT", str(root)), "models/m.sql": "select * from {{ source('v', 'feed') }}"})
done = p.dbt("run")
c.check(done.returncode != 0 and "KeyError" in done.stdout + done.stderr,
        "a brace other than {name}: " + next((l.strip()[:160] for l in (done.stdout + done.stderr).splitlines() if "KeyError" in l), done.stdout[-200:]))
p.write("models/src.yml", SRC.replace("ROOT", str(root)).replace(", columns={'a': 'VARCHAR'}", ", all_varchar=true"))
done = p.dbt("run")
c.check(done.returncode == 0 and p.query("select a from m") == [("1",)], "{name} alone is filled: the source reads feed.csv")
p.cleanup()
con = duck()
row = con.execute(f"select typeof(json), typeof(json->>'n'), json->>'n', json->>'is_test', json->>'missing' "
                  f"from read_ndjson_objects('{root}/feed.jsonl')").fetchone()
c.check(row[:4] == ("JSON", "VARCHAR", "3", "Y") and row[4] is None, f"read_ndjson_objects: {row}")
c.done()
