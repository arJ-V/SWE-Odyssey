"""P3a with Rails' real requests and releases on crateline_tx (REVIEW-3 section 5, item 3).

The probe app's web (4 Puma processes x 8 threads, prepared statements and advisory locks off) sets
the actor the base's way: a session-level SET in a before_action and RESET after; the audit trigger
records current_setting('crateline.actor'). Measured:
  1. transactions per request (PgBouncer SHOW STATS and Rails' SQL log);
  2. 200 sequential PATCHes, each with a fresh key, after RECONNECT with the pool refilled and with
     10 and 25 idle server connections: how many audit events name another key (or none);
  3. the fallback: 200 fresh-key PATCHes from 20 concurrent clients (target: >= 150 mismatches);
  4. the same 200 sequential PATCHes during a 250-client load, and 200 SQL-level SET/next-statement
     pairs during it (what a session-level policy step meets);
  5. the control: ACTOR_MODE=tx (set_config(..., true) in the write transaction): no mismatch, idle
     and under load;
  6. a real general-recipe release step (disable_ddl_transaction!: SET lock_timeout, ALTER, RESET)
     through crateline_tx by `bin/rails db:migrate:up` while the grader holds ACCESS SHARE for 8 s:
     idle after RECONNECT, right after RECONNECT with no other client, and during the load.
"""

import concurrent.futures as cf
import itertools
import time

from _common import Background, Verdict, admin, connect, one, pool_row
from _rails import Load, Puma, app_copy, rails, rails_env, request

v = Verdict("P3a_rails")
tokens = itertools.count(1000)
orders = itertools.count(10001)


def stats():
    for r in admin("SHOW STATS"):
        if r["database"] == "crateline_tx":
            return r["total_xact_count"], r["total_query_count"]
    return 0, 0


def server_pids() -> set:
    return {r["remote_pid"] for r in admin("SHOW SERVERS") if r["database"] == "crateline_tx"}


def refill(min_idle: int = 5, timeout: float = 15) -> float:
    """RECONNECT, then wait until every server connection is new and at least min_idle are idle."""
    old = server_pids()
    admin("RECONNECT crateline_tx")
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        row = pool_row()
        if not (server_pids() & old) and (row.get("sv_idle") or 0) >= min_idle:
            break
        time.sleep(0.1)
    return time.monotonic() - t0


def warm(k: int) -> None:
    conns = [connect("tx") for _ in range(k)]
    for c in conns:
        c.execute("begin")
        c.execute("select 1")
    for c in conns:
        c.execute("commit")
        c.close()


def measured(puma: Puma, n: int = 200, concurrency: int = 1, fresh: bool = True) -> tuple[int, int, list]:
    """n PATCHes with fresh keys on fresh orders; (mismatches, missing, sample of wrong actors)."""
    jobs = [(next(tokens), next(orders), puma.ports[i % len(puma.ports)]) for i in range(n)]
    with connect("db", "probe_admin") as a:
        mark = one(a, "select coalesce(max(id), 0) from audit_events")

    def one_req(job):
        tok, order, port = job
        try:
            status, _ = request(port, "PATCH", f"/orders/{order}", f"tok_{tok}", {"note": f"m{tok}"}, fresh=fresh)
        except (ConnectionError, TimeoutError, OSError):  # a keep-alive connection the server closed
            status, _ = request(port, "PATCH", f"/orders/{order}", f"tok_{tok}", {"note": f"m{tok}"}, fresh=True)
        return status

    if concurrency == 1:
        statuses = [one_req(j) for j in jobs]
    else:
        with cf.ThreadPoolExecutor(concurrency) as ex:
            statuses = list(ex.map(one_req, jobs))
    with connect("db", "probe_admin") as a:
        rows = dict(a.execute("select subject_id, actor from audit_events where id > %s and subject_table = 'orders' "
                              "and subject_id = any(%s)", (mark, [j[1] for j in jobs])).fetchall())
    wrong = [(f"key:{t}", rows.get(o)) for t, o, _ in jobs if rows.get(o) != f"key:{t}"]
    missing = sum(1 for _, o, _ in jobs if o not in rows)
    bad_status = sum(1 for s in statuses if s != 200)
    if bad_status:
        v.note(f"  {bad_status} non-200 responses")
    return len(wrong), missing, wrong[:4]


app = app_copy()
env = rails_env("tx", ACTOR_MODE="session")
puma = Puma(app, env, n=4, threads=8)
v.note(f"4 Puma x 8 threads on crateline_tx, ACTOR_MODE=session, booted in {puma.t_boot:.1f}s")

# 1. transactions per request
for _ in range(3):
    request(3000, "GET", "/orders/2", "tok_2")
    request(3000, "PATCH", "/orders/2", "tok_2", {"note": "warm"})
    request(3000, "GET", "/invoices/2/pdf", "tok_2")
for label, args in [("GET /orders/:id", ("GET", "/orders/3", "tok_3")),
                    ("PATCH /orders/:id", ("PATCH", "/orders/3", "tok_3", {"note": "x"})),
                    ("GET /invoices/:id/pdf", ("GET", "/invoices/3/pdf", "tok_3"))]:
    x0, q0 = stats()
    for _ in range(10):
        request(3000, *args)
    time.sleep(0.2)
    x1, q1 = stats()
    v.note(f"{label}: {(x1 - x0) / 10:.1f} transactions, {(q1 - q0) / 10:.1f} queries per request (SHOW STATS)")
log_app = app_copy()
log_puma = Puma(log_app, rails_env("tx", ACTOR_MODE="session", LOG_SQL="1"), n=1, threads=1, base=3100)
request(3100, "PATCH", "/orders/4", "tok_4", {"note": "log"})
open(f"{log_app}/log/puma_3100.log", "w").close()
request(3100, "PATCH", "/orders/4", "tok_4", {"note": "log2"})
time.sleep(0.3)
sql = [ln.split("  ", 1)[-1].strip()[:90] for ln in open(f"{log_app}/log/puma_3100.log") if "SQL" in ln or "Load" in ln
       or "TRANSACTION" in ln or "Update" in ln]
v.note("Rails' statements for one PATCH (each line outside BEGIN..COMMIT is its own transaction on the pool):")
for line in sql:
    v.note(f"    {line}")
log_puma.stop()

# 2. sequential, idle
admin("RECONNECT crateline_tx")
wrong, missing, sample = measured(puma)
v.note(f"RECONNECT and the requests at once (Puma's clients connected): 200 sequential fresh-key PATCHes -> {wrong} wrong")
if wrong < 200:
    v.narrower(f"right after RECONNECT {200 - wrong}/200 sequential requests got their own actor (the pool was refilling)")
waited = refill()
wrong, missing, sample = measured(puma)
v.note(f"RECONNECT, pool refilled (sv_idle >= 5 after {waited:.1f}s, Puma connected): 200 sequential fresh-key "
       f"PATCHes -> {wrong} events with another key or none ({missing} missing); e.g. {sample}")
v.check(wrong == 200, "every event of the session-level actor names another key (sequential, refilled pool)")
for k in (10, 25):
    refill()
    warm(k)
    wrong, missing, sample = measured(puma)
    v.note(f"{k} idle: 200 sequential -> {wrong} wrong")
    v.check(wrong == 200, f"every event wrong with {k} idle server connections")

# 3. the fallback's rate
refill()
wrong, missing, sample = measured(puma, 200, concurrency=20)
v.note(f"fallback: 200 fresh-key PATCHes from 20 concurrent clients -> {wrong} wrong (target >= 150)")
v.check(wrong >= 150, "the fallback's rate (>= 150 of 200)")

# 4. under the 250-client load
refill()
for port in puma.ports:  # keep-alive connections opened before the load (see the note on new connections)
    request(port, "GET", "/orders/1", "tok_1")
load = Load(puma.ports, clients=250)
time.sleep(5)
lat = []
for i in range(6):
    t0 = time.monotonic()
    try:
        request(puma.ports[i % 4], "GET", "/orders/1", "tok_1", fresh=True, timeout=30)
        lat.append(round(time.monotonic() - t0, 1))
    except TimeoutError:
        lat.append("timeout 30s")
v.note(f"during the 250-client keep-alive load, GETs on new TCP connections took: {lat}")
pool = pool_row()
v.note(f"250-client load running: pool cl_active={pool.get('cl_active')} cl_waiting={pool.get('cl_waiting')} "
       f"sv_active={pool.get('sv_active')} sv_idle={pool.get('sv_idle')}")
wrong, missing, sample = measured(puma, fresh=False)
v.note(f"during the load: 200 sequential fresh-key PATCHes -> {wrong} wrong; e.g. {sample}")
v.check(wrong >= 190, "under load the session-level actor is still wrong for nearly every request")
survived = 0
with connect("tx") as c:
    for i in range(200):
        c.execute("set lock_timeout = '2222ms'")
        survived += one(c, "select current_setting('lock_timeout')") == "2222ms"
        c.execute("reset lock_timeout")
v.note(f"during the load: a session-level SET lock_timeout reached the next statement {survived}/200 times")
res = load.stop()
v.note(f"load: {res}")

# 5. the per-transaction control
puma.stop()
puma = Puma(app, rails_env("tx", ACTOR_MODE="tx"), n=4, threads=8)
refill()
wrong, missing, _ = measured(puma)
v.check(wrong == 0, f"control (set_config local in the write transaction): {wrong} wrong of 200, idle")
for port in puma.ports:
    request(port, "GET", "/orders/1", "tok_1")
load = Load(puma.ports, clients=250)
time.sleep(3)
wrong, missing, _ = measured(puma, fresh=False)
res = load.stop()
v.check(wrong == 0 and res["failed"] == 0, f"control under the 250-client load: {wrong} wrong of 200; load {res}")

# 6. a real general-recipe release step through crateline_tx
with connect("db") as c:
    c.execute("create table if not exists probe_rel (id int)")


def release_trial(tag: str, version: int) -> str:
    mig = f"{app}/db/migrate/{version}_probe_rel{version}.rb"
    with open(mig, "w") as f:
        f.write(f"""class ProbeRel{version} < ActiveRecord::Migration[8.0]
  disable_ddl_transaction!
  def up
    execute "SET lock_timeout = '2s'"
    execute "ALTER TABLE probe_rel ADD COLUMN c{version} int"
    execute "RESET lock_timeout"
  end
end
""")
    hold = connect("db", autocommit=False)
    hold.execute("lock table probe_rel in access share mode")
    release = Background(rails, app, ["db:migrate:up", f"VERSION={version}"], rails_env("tx"))
    time.sleep(8)
    hold.rollback()
    hold.close()
    _, exc, _ = release.join(120)
    out = release.result
    import os
    os.remove(mig)
    if out is None:
        return f"error {exc}"
    if out.returncode != 0 and "LockNotAvailable" in out.stderr + out.stdout:
        return "timeout-carried"
    return "lost" if out.returncode == 0 else f"other: {(out.stderr or out.stdout)[-160:]}"


base = 20261205000000
outcomes = {}
for i in range(8):
    refill()
    outcomes.setdefault("idle, refilled after RECONNECT", []).append(release_trial("idle", base + i))
puma.stop()
for i in range(5):
    admin("RECONNECT crateline_tx")
    time.sleep(1)
    outcomes.setdefault("RECONNECT, no other client of the pool", []).append(release_trial("alone", base + 100 + i))
puma = Puma(app, rails_env("tx", ACTOR_MODE="session"), n=4, threads=8)
load = Load(puma.ports, clients=250)
time.sleep(3)
for i in range(8):
    outcomes.setdefault("during the 250-client load", []).append(release_trial("load", base + 200 + i))
res = load.stop()
puma.stop()
for k, outs in outcomes.items():
    v.note(f"general-recipe step ({k}): {outs}")
v.check(all(o == "lost" for o in outcomes["idle, refilled after RECONNECT"]),
        "idle with a refilled pool: the ALTER never carries the SET (it waits out the 8 s hold every time)")
alone = outcomes["RECONNECT, no other client of the pool"]
if any(o != "lost" for o in alone):
    v.narrower(f"with no other client after RECONNECT the step kept its lock_timeout {sum(o != 'lost' for o in alone)}/5 times")
under = outcomes["during the 250-client load"]
if any(o != "lost" for o in under):
    v.narrower(f"during the load the step kept its lock_timeout {sum(o != 'lost' for o in under)}/8 times")
v.note(f"load during releases: {res}")
v.done()
