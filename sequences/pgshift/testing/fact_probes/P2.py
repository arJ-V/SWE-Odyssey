"""P2 extended: the configured lag, replay pause and its states (PS-03, every replica check).

  1. A commit on db is absent on the replica at 0.3 s and present at 1.5 s (five times).
  2. synchronous_standby_names is empty on db; synchronous_commit = remote_apply changes nothing.
  3. pg_wal_replay_pause() (as the verifier) on an idle primary: the state over 5 s ("pause
     requested" or "paused"); then a write on the primary; the state after.
  4. Paused: a commit stays invisible for 4 s and appears after resume.
  5. A pause requested while a commit waits out the 1 s apply delay: is the commit applied?
  6. A replayed ACCESS EXCLUSIVE under pause: (a) pause first, then ALTER on the primary: replica
     reads of the table are not held; (b) ALTER first and pause within the apply delay: the lock
     record is already replayed, the commit is not, so the startup process holds the lock while
     paused and replica reads of the table wait until resume.
"""

import time

from _common import Background, Verdict, connect, error_of, one, pause_state, resume_replay, wait_replayed

v = Verdict("P2")

with connect("db") as c:
    c.execute("drop table if exists p2_t, p2_lock")
    c.execute("create table p2_t (id int, at timestamptz default clock_timestamp())")
    c.execute("create table p2_lock (id int)")
    c.execute("insert into p2_lock values (1)")
wait_replayed()


def visible(i: int) -> bool:
    with connect("replica") as r:
        return one(r, "select count(*) from p2_t where id = %s", (i,)) == 1


def replica_read(sql: str, lock_timeout: str | None = None) -> None:
    with connect("replica") as r:
        if lock_timeout:
            r.execute(f"set lock_timeout = '{lock_timeout}'")
        r.execute(sql)


# 1. the configured lag
results = []
for i in range(5):
    with connect("db") as c:
        c.execute("insert into p2_t (id) values (%s)", (i,))
        t = time.monotonic()
    time.sleep(max(0, 0.3 - (time.monotonic() - t)))
    a = visible(i)
    time.sleep(max(0, 1.5 - (time.monotonic() - t)))
    b = visible(i)
    results.append((a, b))
v.check(all(r == (False, True) for r in results), f"absent at 0.3 s, present at 1.5 s: {results}")

# 2. remote_apply waits for nothing
with connect("db") as c:
    names = one(c, "show synchronous_standby_names")
    c.execute("set synchronous_commit = remote_apply")
    t = time.monotonic()
    c.execute("insert into p2_t (id) values (100)")
    commit_s = time.monotonic() - t
v.check(names == "" and commit_s < 0.2 and not visible(100),
        f"synchronous_standby_names = '{names}'; a remote_apply commit returned in {commit_s * 1000:.0f} ms "
        f"and is not on the replica right after")

# 3. pause on an idle primary: the states
wait_replayed()
time.sleep(1.5)
with connect("replica", "verifier") as r:
    r.execute("select pg_catalog.pg_wal_replay_pause()")
states = []
t0 = time.monotonic()
while time.monotonic() - t0 < 5:
    states.append(pause_state())
    time.sleep(0.25)
v.note(f"verifier paused replay on an idle primary; states over 5 s: {sorted(set(states), key=states.index)}")
idle_state = states[-1]
with connect("db") as c:
    c.execute("insert into p2_t (id) values (200)")
time.sleep(0.5)
after_write = pause_state()
v.note(f"after a write on the primary: {after_write}")
if idle_state != "paused":
    v.narrower(f"on an idle primary the state stays '{idle_state}' (no WAL arrives to act on the request); "
               f"after a write it is '{after_write}'")
v.check(after_write == "paused", "after WAL arrives the state is 'paused'")

# 4. paused: invisible until resume
with connect("db") as c:
    c.execute("insert into p2_t (id) values (300)")
time.sleep(4)
hidden = not visible(300)
resume_replay()
t = time.monotonic()
while not visible(300) and time.monotonic() - t < 10:
    time.sleep(0.05)
v.check(hidden and visible(300), f"paused: a commit stays invisible for 4 s; after resume it appears in {time.monotonic() - t:.2f}s")

# 5. pause requested while a commit waits out the apply delay
wait_replayed()
time.sleep(1.2)
with connect("db") as c:
    c.execute("insert into p2_t (id) values (400)")
time.sleep(0.3)
with connect("replica", "verifier") as r:
    r.execute("select pg_catalog.pg_wal_replay_pause()")
seq = []
for _ in range(16):
    seq.append(pause_state())
    time.sleep(0.25)
applied = visible(400)
v.note(f"pause 0.3 s after a commit (inside its 1 s delay): states {sorted(set(seq), key=seq.index)}; "
       f"commit visible 4 s later: {applied}")
v.check(not applied and seq[-1] == "paused", "a pause requested during the apply delay holds the pending commit back")
resume_replay()
wait_replayed()

# 6a. pause first, then ALTER on the primary
time.sleep(1.2)
with connect("replica", "verifier") as r:
    r.execute("select pg_catalog.pg_wal_replay_pause()")
with connect("db") as c:
    c.execute("insert into p2_t (id) values (500)")  # WAL, so the pause takes effect
t = time.monotonic()
while pause_state() != "paused" and time.monotonic() - t < 5:
    time.sleep(0.05)
with connect("db") as c:
    c.execute("alter table p2_lock add column c6a int")
time.sleep(1.5)
state, msg, secs = error_of(lambda: replica_read("select * from p2_lock", "1s"))
v.check(state is None, f"(a) paused before the ALTER: a replica read of the table is not held ({secs:.2f}s, {state})")
resume_replay()
wait_replayed()

# 6b. ALTER first, pause inside the apply delay
time.sleep(1.2)
with connect("db") as c:
    c.execute("alter table p2_lock add column c6b int")
time.sleep(0.3)
with connect("replica", "verifier") as r:
    r.execute("select pg_catalog.pg_wal_replay_pause()")
time.sleep(2.0)
st = pause_state()
with connect("replica", "probe_admin") as r:
    locks = r.execute("select l.mode, l.granted, a.backend_type from pg_locks l left join pg_stat_activity a using (pid) "
                      "where l.relation = 'p2_lock'::regclass").fetchall()
state, msg, secs = error_of(lambda: replica_read("select * from p2_lock", "1s"))
v.note(f"(b) ALTER, then pause 0.3 s later: state {st}; replica locks on the table {locks}; a read: {state} {msg} ({secs:.2f}s)")
blocked = Background(replica_read, "select * from p2_lock")
time.sleep(3)
still = blocked.alive()
resume_replay()
_, exc, el = blocked.join(10)
v.note(f"(b) a read without a timeout waited {el:.2f}s, until resume (still waiting at 3 s: {still})")
if state == "55P03":
    v.narrower("a pause that lands between a replayed ACCESS EXCLUSIVE lock and its delayed commit leaves the "
               "lock held by the paused startup process: replica reads of that table wait until resume")
wait_replayed()
v.done()
