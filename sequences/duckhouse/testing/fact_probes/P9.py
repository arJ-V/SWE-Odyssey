"""P9: delete+insert deletes the target rows whose keys are in the batch and inserts the whole batch:
duplicates inside the batch are inserted; keys absent from the batch are untouched."""
from _common import Checks, DbtProject

c = Checks("P9")
MODEL = """\
{{ config(materialized='incremental', incremental_strategy='delete+insert', unique_key='event_id') }}
select * from (values {% if is_incremental() %}(7, 2, 'batch'), (7, 2, 'batch-again'){% else %}(7, 1, 'first'), (7, 2, 'first'), (8, 1, 'first'){% endif %}) t(event_id, org_id, tag)
"""
p = DbtProject({"models/f.sql": MODEL})
first = p.dbt("run")
second = p.dbt("run")
rows = sorted(p.query("select event_id, org_id, tag from f")) if second.returncode == 0 else second.stdout[-800:]
c.check(first.returncode == 0 and second.returncode == 0, "two runs")
c.check(rows == [(7, 2, "batch"), (7, 2, "batch-again"), (8, 1, "first")],
        f"after a batch of two rows with key 7: {rows} (org 1's event 7 deleted, both batch rows inserted, key 8 untouched)")
p.cleanup()
c.done()
