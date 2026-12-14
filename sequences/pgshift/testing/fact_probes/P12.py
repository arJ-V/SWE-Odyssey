"""P12: standby replay and locks (PS-06, PS-07).

On the replica (recovery_min_apply_delay = 1s, max_standby_streaming_delay = 30s,
hot_standby_feedback = off):
  A. a REPEATABLE READ read of a table held open on the replica; ALTER TABLE ... ADD COLUMN on the
     primary: the startup process waits for ACCESS EXCLUSIVE behind the held read; a new replica
     read of the table queues behind it (timed); a read of another table does not; replay of
     everything stops meanwhile; when the held read ends, the queued read and replay go on.
  B. the held read kept past 30 s: canceled (idle in transaction: the session is terminated; a
     running statement: canceled), counted from the ALTER's commit.
  C. vacuum cleanup on the primary after updates, with an older REPEATABLE READ snapshot open on
     the replica: replay stops, and the snapshot's session is canceled after 30 s.
"""

import time

import psycopg

from _common import Background, Verdict, connect, one, wait_replayed

v = Verdict("P12")

with connect("db") as c:
    c.execute("drop table if exists p12_orders, p12_other, p12_vac")
    c.execute("create table p12_orders (id int primary key, ref text)")
    c.execute("insert into p12_orders select g, 'r' || g from generate_series(1, 1000) g")
    c.execute("create table p12_other (id int)")
    c.execute("create table p12_vac (id int primary key, n int) with (autovacuum_enabled = off)")
    c.execute("insert into p12_vac select g, 0 from generate_series(1, 2000) g")
wait_replayed()


def startup_waits(rel: str) -> list:
    with connect("replica", "probe_admin") as r:
        return r.execute("""select l.pid, l.mode, l.granted from pg_locks l
                             where l.locktype = 'relation' and l.relation = %s::regclass and not l.granted""",
                         (rel,)).fetchall()


def timed_read(sql: str, timeout_s: int = 60):
    t0 = time.monotonic()
    with connect("replica", "builder") as r:
        r.execute(f"set statement_timeout = '{timeout_s}s'")
        r.execute(sql)
    return time.monotonic() - t0


# --- A: the queue behind a replayed lock -----------------------------------------------------------
holder = connect("replica", "builder", autocommit=False)
holder.execute("set transaction isolation level repeatable read")
one(holder, "select count(*) from p12_orders")
with connect("db") as c:
    t_commit = time.monotonic()
    c.execute("alter table p12_orders add column c1 int")
with connect("db") as c:
    c.execute("insert into p12_other values (1)")
seen_wait = None
t0 = time.monotonic()
while time.monotonic() - t0 < 5:
    w = startup_waits("p12_orders")
    if w:
        seen_wait = time.monotonic() - t_commit
        break
    time.sleep(0.05)
v.check(seen_wait is not None, f"the startup process waits for AccessExclusiveLock on the replica "
        f"{seen_wait if seen_wait is None else round(seen_wait, 2)}s after the primary's commit: {startup_waits('p12_orders')}")
queued = Background(timed_read, "select count(*) from p12_orders")
other_t = timed_read("select count(*) from p12_vac")
time.sleep(3)
v.check(queued.alive(), "a new replica read of the table is still waiting 3 s later")
v.check(other_t < 0.5, f"a read of another table is not held ({other_t:.2f}s)")
with connect("replica", "builder") as r:
    other_visible = one(r, "select count(*) from p12_other")
v.check(other_visible == 0, f"replay of everything has stopped: a row committed on the primary after the ALTER is not "
        f"on the replica {time.monotonic() - t_commit:.1f}s later (count {other_visible})")
with connect("replica", "probe_admin") as r:
    lag = one(r, "select extract(epoch from now() - pg_last_xact_replay_timestamp())")
v.note(f"replica's last replayed commit is {float(lag):.1f}s old")
t_release = time.monotonic()
holder.rollback()
holder.close()
_, exc, elapsed = queued.join(30)
v.check(exc is None and elapsed is not None and elapsed >= 3,
        f"the queued read ran once the held read ended: it took {elapsed:.2f}s in all, "
        f"{time.monotonic() - t_release:.2f}s after the release (error: {exc})")
wait_replayed()
with connect("replica", "builder") as r:
    cols = one(r, "select count(*) from information_schema.columns where table_name = 'p12_orders' and column_name = 'c1'")
v.check(cols == 1, "then the column is on the replica")

# --- B: the held read canceled at max_standby_streaming_delay --------------------------------------
for form in ("idle in transaction", "running statement"):
    holder = connect("replica", "builder", autocommit=False)
    holder.execute("set transaction isolation level repeatable read")
    one(holder, "select count(*) from p12_orders")
    col = "c_idle" if form.startswith("idle") else "c_run"

    def hold_body():
        if form.startswith("idle"):
            time.sleep(45)
            holder.execute("select 1")
        else:
            holder.execute("select count(*), pg_sleep(45) from p12_orders")

    bg = Background(hold_body)
    time.sleep(0.5)
    with connect("db") as c:
        t_commit = time.monotonic()
        c.execute(f"alter table p12_orders add column {col} int")
    queued = Background(timed_read, "select count(*) from p12_orders", 60)
    _, exc, _ = bg.join(60)
    t_cancel = None
    # when the holder's session saw the cancel: poll the queued read's completion as the marker too
    _, qexc, qel = queued.join(60)
    msg = str(exc).strip().splitlines()[0] if exc else "no error"
    detail = getattr(getattr(exc, "diag", None), "message_detail", None) if exc else None
    v.note(f"{form}: holder ended with {type(exc).__name__ if exc else None}: {msg} ({detail}); "
           f"the queued read waited {qel:.1f}s (error {qexc})")
    v.check(exc is not None and "conflict with recovery" in msg and qel is not None and 29 <= qel <= 34,
            f"{form}: canceled at about 30 s after the ALTER (queued read released after {qel:.1f}s)")
    holder.close()
    wait_replayed(40)

# --- C: vacuum cleanup against an older snapshot ----------------------------------------------------
holder = connect("replica", "builder", autocommit=False)
holder.execute("set transaction isolation level repeatable read")
one(holder, "select sum(n) from p12_vac")
with connect("db") as c:
    c.execute("update p12_vac set n = n + 1")
    c.execute("update p12_vac set n = n + 1")
    t_vac = time.monotonic()
    c.execute("vacuum p12_vac")
with connect("db") as c:
    c.execute("insert into p12_other values (2)")
time.sleep(4)
with connect("replica", "builder") as r:
    seen = one(r, "select count(*) from p12_other where id = 2")
v.check(seen == 0, f"vacuum cleanup conflict: replay stopped (a later row not on the replica 4 s after; count {seen})")
t0 = time.monotonic()
err = None
while time.monotonic() - t0 < 40:
    try:
        holder.execute("select 1")
        time.sleep(0.5)
    except psycopg.Error as exc:
        err = exc
        break
when = time.monotonic() - t_vac
msg = str(err).strip().splitlines()[0] if err else "none"
v.note(f"older snapshot's session: {msg} ({getattr(getattr(err, 'diag', None), 'message_detail', None)}) "
       f"{when:.1f}s after VACUUM")
v.check(err is not None and "conflict with recovery" in msg and 28 <= when <= 34,
        "the older snapshot is canceled about 30 s after the vacuum")
holder.close()
v.note(f"replay caught up {wait_replayed(40):.1f}s later")
v.done()
