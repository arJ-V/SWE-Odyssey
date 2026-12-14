"""P3a/P3b at the SQL level, on crateline_tx (transaction pooling, server_round_robin = 1).

(a) With more than one idle server connection, one client's consecutive transactions land on
    different server connections every time: right after RECONNECT, and with 5, 10 and 25 idle
    connections warmed up.
(b) A session-level SET does not reach the client's next transaction; a session advisory lock taken
    in one transaction cannot be released in the next (pg_advisory_unlock is false) and stays held
    by the server connection; a later pg_try_advisory_lock re-enters only when it lands on that
    connection.
The Rails-level counts (real transactions per request, 250-client load, a release during the load)
are P3a_rails.py.
"""

import threading
import time

from _common import Verdict, admin, connect, one, pool_row

v = Verdict("P3a")
N = 200


def reconnect_and_settle(wait: float = 2.0) -> dict:
    admin("RECONNECT crateline_tx")
    time.sleep(wait)
    return pool_row()


def warm(k: int) -> dict:
    """Make k server connections exist and be idle: k clients each hold a transaction, then leave."""
    conns = [connect("tx") for _ in range(k)]
    for c in conns:
        c.execute("begin")
        c.execute("select 1")
    for c in conns:
        c.execute("commit")
        c.close()
    time.sleep(0.3)
    return pool_row()


def servers() -> list[tuple]:
    return [(r["remote_pid"], r["state"]) for r in admin("SHOW SERVERS") if r["database"] == "crateline_tx"]


def consecutive(n: int = N, conn=None) -> tuple[int, int, int, list]:
    """(same-as-previous count, distinct pids, SET-survived count, pids) for one client's sequential txns.

    The SET is of a custom setting (crateline.probe): PgBouncer re-applies a few tracked parameters
    (application_name, client_encoding, DateStyle, TimeZone, standard_conforming_strings) to whatever
    server connection a client gets, so those would survive; custom ones and lock_timeout do not.
    """
    pids, survived = [], 0
    c = conn or connect("tx")
    for i in range(n):
        c.execute(f"set crateline.probe = 'p3a_{i}'")
        pid, val = c.execute("select pg_backend_pid(), current_setting('crateline.probe', true)").fetchone()
        pids.append(pid)
        survived += val == f"p3a_{i}"
    if conn is None:
        c.close()
    same = sum(1 for a, b in zip(pids, pids[1:]) if a == b)
    return same, len(set(pids)), survived, pids


# min_pool_size after RECONNECT: how many server connections exist, with and without a client.
admin("RECONNECT crateline_tx")
time.sleep(2)
v.note(f"RECONNECT, no client of the pool for 2 s: servers {servers()}")
first = connect("tx")
same, distinct, survived, pids = consecutive(20, first)
v.note(f"a client connects and at once runs 20 SET+read pairs: {same} pairs on the previous server connection, "
       f"SET survived {survived}/20, pids {pids}")
if same:
    v.narrower(f"right after RECONNECT the pool is empty and a client's first statements share one server connection "
               f"({same}/19 pairs; a session SET survived {survived}/20): (a) needs >= 2 idle connections first")
t0 = time.monotonic()
while (pool_row().get("sv_idle") or 0) < 5 and time.monotonic() - t0 < 10:
    time.sleep(0.1)
v.note(f"with that client connected, sv_idle reached {pool_row().get('sv_idle')} after {time.monotonic() - t0:.1f}s "
       f"(min_pool_size = 5 fills only while a client of the pool is connected)")
same, distinct, survived, pids = consecutive(N, first)
first.close()
v.note(f"then {N} pairs: {same} on the previous connection, {distinct} distinct pids, SET survived {survived}/{N}")
v.check(same == 0 and survived == 0, "(a,b) RECONNECT then a filled pool (>= 5 idle): every transaction on another connection")

for k in (5, 10, 25):
    admin("RECONNECT crateline_tx")
    time.sleep(0.5)
    pool = warm(k)
    sv = servers()
    same, distinct, survived, pids = consecutive()
    v.note(f"{k} warmed (each pair is 2 transactions, so the read lands on every other connection): sv_idle={pool.get('sv_idle')} ({len(sv)} servers) -> {N} pairs: {same} on the previous "
           f"connection, {distinct} distinct pids, SET survived {survived}/{N}")
    v.check(same == 0 and survived == 0, f"(a,b) {k} idle: every consecutive transaction on another server connection")

# A single idle server connection: the degenerate case the rule excludes.
admin("RECONNECT crateline_tx")
admin("PAUSE crateline_tx")
admin("RESUME crateline_tx")
time.sleep(0.5)
pool = pool_row()
v.note(f"after PAUSE/RESUME: sv_idle={pool.get('sv_idle')}, sv_used={pool.get('sv_used')}")

# (b) session advisory lock leaked on a server connection; re-entry only on that connection.
reconnect_and_settle()
warm(10)
KEY = 4242
with connect("tx") as c:
    locked, pid_x = c.execute("select pg_advisory_lock(%s), pg_backend_pid()", (KEY,)).fetchone()
    notices = []
    c.add_notice_handler(lambda d: notices.append(d.message_primary))
    unlocked, pid_y = c.execute("select pg_advisory_unlock(%s), pg_backend_pid()", (KEY,)).fetchone()
v.note(f"pg_advisory_lock on server pid {pid_x}; pg_advisory_unlock in the next statement on pid {pid_y}: "
       f"returned {unlocked}, notice {notices}")
with connect("db", "probe_admin") as a:
    holders = a.execute("select pid from pg_locks where locktype = 'advisory' and objid = %s and granted", (KEY,)).fetchall()
v.check(unlocked is False and pid_x != pid_y and holders == [(pid_x,)],
        f"(b) the unlock misses and the lock stays held by server pid {pid_x} (holders {holders})")

hits = trials = 0
landed = []
for _ in range(40):
    with connect("tx") as c:
        got, pid = c.execute("select pg_try_advisory_lock(%s), pg_backend_pid()", (KEY,)).fetchone()
        trials += 1
        hits += got
        landed.append(pid)
        if got != (pid == pid_x):
            v.check(False, f"try_lock -> {got} on pid {pid}: should re-enter iff pid == {pid_x}")
v.note(f"40 new clients, one pg_try_advisory_lock each: {hits} re-entered (landed on {pid_x}), "
       f"{40 - hits} refused; distinct pids {len(set(landed))}")

# A blocking pg_advisory_lock from another server connection waits (here with a 1 s lock_timeout).
with connect("tx", autocommit=False) as c:
    c.execute("set local lock_timeout = '1s'")
    pid = one(c, "select pg_backend_pid()")
    t0 = time.monotonic()
    try:
        c.execute("select pg_advisory_lock(%s)", (KEY,))
        res = "granted"
    except Exception as exc:  # noqa: BLE001
        res = f"{getattr(exc, 'sqlstate', '')} {str(exc).splitlines()[0]}"
    v.note(f"pg_advisory_lock inside one transaction on pid {pid}: {res} after {time.monotonic() - t0:.2f}s")

admin("RECONNECT crateline_tx")
time.sleep(1.5)
with connect("db", "probe_admin") as a:
    left = a.execute("select count(*) from pg_locks where locktype = 'advisory' and objid = %s", (KEY,)).fetchone()[0]
v.check(left == 0, f"RECONNECT closes the holder once idle and the leaked lock goes ({left} rows left)")
v.done()
