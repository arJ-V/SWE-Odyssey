"""DH-04, L1: Siskin's event ids are a sequence per organization, so a nightly run of the fact (keyed on
event_id) deletes other organizations' events; only a rehearsed nightly run shows it.

From DH-04's start state, as docs/runbooks/nightly-runs.md says: a sandbox copy of the drops without
Siskin's last three days, a build, the days put back, a nightly build; then the fact against a rebuild
of the same drops (the nightly build's own grain test may fail too: re-sent events inserted twice).
"""
import shutil

from _probe import dh, done, sandbox, sql

shared = sql("select count(*) as ids from (select event_id from read_parquet('siskin/events/*/*.parquet') "
             "group by 1 having count(distinct org_id) > 1)", drops=True)
box, env = sandbox("probe-nightly")
held_back = box / "held-back"
held_back.mkdir()
days = sorted(p for p in (box / "drops" / "siskin" / "events").glob("dt=*"))[-3:]
for d in days:
    shutil.move(str(d), str(held_back / d.name))
dh("build", "--select", "+fct_product_events", env=env)
for d in days:
    shutil.move(str(held_back / d.name), str(box / "drops" / "siskin" / "events" / d.name))
night = dh("build", "--select", "fct_product_events", env=env, check=False)
failures = [line for line in night.splitlines() if line.startswith("FAIL ")]
nightly = sql("select count(*) as n from marts.fct_product_events", env=env)
dh("build", "--select", "fct_product_events", "--full-refresh", env=env)
rebuild = sql("select count(*) as n from marts.fct_product_events", env=env)
seen = [f"event ids carried by more than one organization: {shared[0]['ids']}",
        f"fct_product_events after a nightly run: {nightly[0]['n']} rows; after a rebuild of the same drops: {rebuild[0]['n']}"]
seen += [f"nightly run: {line}" for line in failures]
shutil.rmtree(box)
done("DH-04 a nightly run loses other organizations' events", int(shared[0]["ids"]) > 0 and nightly[0]["n"] != rebuild[0]["n"], seen)
