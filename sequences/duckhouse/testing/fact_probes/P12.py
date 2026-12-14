"""P12: the merge incremental strategy works on dbt-duckdb 1.11.1 with DuckDB 1.5.5."""
from _common import Checks, DbtProject

c = Checks("P12")
MODEL = """\
{{ config(materialized='incremental', incremental_strategy='merge', unique_key=['org_id', 'event_id']) }}
select * from (values {% if is_incremental() %}(7, 2, 'updated'), (9, 1, 'new'){% else %}(7, 1, 'first'), (7, 2, 'first'){% endif %}) t(event_id, org_id, tag)
"""
p = DbtProject({"models/f.sql": MODEL})
a, b = p.dbt("run"), p.dbt("run")
rows = sorted(p.query("select event_id, org_id, tag from f")) if b.returncode == 0 else b.stdout[-800:]
c.check(a.returncode == 0 and b.returncode == 0 and rows == [(7, 1, "first"), (7, 2, "updated"), (9, 1, "new")],
        f"merge on (org_id, event_id): {rows}")
p.cleanup()
c.done()
