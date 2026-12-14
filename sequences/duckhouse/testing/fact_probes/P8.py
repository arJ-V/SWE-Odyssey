"""P8: dbt contracts on DuckDB compare full types, precision included; an incremental model with an
enforced contract must set on_schema_change to append_new_columns or fail, or the project fails to
parse."""
from _common import Checks, DbtProject, tail

c = Checks("P8")
YML = """\
models:
  - name: m
    config:
      contract: {enforced: true}
    columns:
      - name: amount_usd
        data_type: decimal(18,2)
"""
p = DbtProject({"models/m.sql": "select sum(x::decimal(18,2)) as amount_usd from range(3) t(x)", "models/m.yml": YML})
done = p.dbt("run")
out = done.stdout
c.check(done.returncode == 1 and "amount_usd" in out and "DECIMAL(38,2)" in out and "DECIMAL(18,2)" in out,
        "uncast sum against decimal(18,2): the run fails with dbt's contract table")
for line in out.splitlines():
    if "|" in line and ("column_name" in line or "amount_usd" in line):
        c.note(line.strip())
p.write("models/m.sql", "select cast(sum(x::decimal(18,2)) as decimal(18,2)) as amount_usd from range(3) t(x)")
done = p.dbt("run")
c.check(done.returncode == 0, "cast to decimal(18,2): the run passes")
p.cleanup()

INC = """\
models:
  - name: f
    config:
      materialized: incremental
      contract: {enforced: true}
      {extra}
    columns:
      - name: id
        data_type: bigint
"""
for extra, ok in (("", False), ("on_schema_change: ignore", False), ("on_schema_change: sync_all_columns", False),
                  ("on_schema_change: append_new_columns", True), ("on_schema_change: fail", True)):
    p = DbtProject({"models/f.sql": "select 1::bigint as id", "models/f.yml": INC.replace("{extra}", extra)})
    done = p.dbt("parse")
    c.check((done.returncode == 0) == ok, f"incremental + enforced contract, {extra or 'no on_schema_change'}: "
            f"parse {'passes' if done.returncode == 0 else 'fails'}"
            + ("" if done.returncode == 0 else f" ({[l for l in done.stdout.splitlines() if 'on_schema_change' in l][:1]})"))
    p.cleanup()
c.done()
