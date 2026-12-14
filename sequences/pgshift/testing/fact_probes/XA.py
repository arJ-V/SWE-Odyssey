"""XA: a transaction-level advisory lock held in an open transaction through crateline_tx
(REVIEW-3 section 5, item 1; SEQUENCE.md "Probes to run before building").

Client A (its own process) opens a transaction through crateline_tx and takes
pg_advisory_xact_lock(k). Then: does the lock hold while the transaction stays open (other clients
through the pool and direct are refused, A's server connection stays assigned to it)? When A's
process is killed (SIGKILL: the kernel closes its socket), is the lock released at once? Two forms:
A idle in its transaction (the lease REVIEW-3 describes), and A killed while a statement runs on
its server connection.
"""

import os
import signal
import subprocess
import sys
import time

from _common import Verdict, admin, connect, one, url

v = Verdict("XA")
KEY = 90210

CHILD = r"""
import sys, time, psycopg
conn = psycopg.connect(sys.argv[1], autocommit=False, prepare_threshold=None)
pid = conn.execute("select pg_backend_pid() from (select pg_advisory_xact_lock(%s)) x" % sys.argv[2]).fetchone()[0]
print(pid, flush=True)
if sys.argv[3] == "running":
    conn.execute("select pg_sleep(25)")
time.sleep(600)
"""


def holders() -> list:
    with connect("db", "probe_admin") as a:
        return [r[0] for r in a.execute("select pid from pg_locks where locktype = 'advisory' and objid = %s and granted",
                                        (KEY,)).fetchall()]


def try_lock(target: str) -> bool:
    with connect(target) as c:
        c.execute("begin")
        got = one(c, "select pg_try_advisory_xact_lock(%s)", (KEY,))
        c.execute("rollback")
        return got


for form in ("idle", "running"):
    child = subprocess.Popen([sys.executable, "-c", CHILD, url("tx"), str(KEY), form], stdout=subprocess.PIPE, text=True)
    server_pid = int(child.stdout.readline())
    time.sleep(1.0)
    v.check(holders() == [server_pid], f"[{form}] A holds the xact lock on server pid {server_pid}")
    refused = [try_lock("tx") for _ in range(12)] + [try_lock("db")]
    v.check(not any(refused), f"[{form}] 12 other clients through crateline_tx and one direct are refused: {refused}")
    time.sleep(5)
    assigned = [r for r in admin("SHOW SERVERS") if r["remote_pid"] == server_pid]
    v.check(holders() == [server_pid] and assigned and assigned[0]["state"] == "active",
            f"[{form}] 6 s later the lock still holds and A's server connection is still assigned to A "
            f"(state {assigned[0]['state'] if assigned else None})")
    t_kill = time.monotonic()
    os.kill(child.pid, signal.SIGKILL)
    child.wait()
    released = None
    while time.monotonic() - t_kill < 40:
        if not holders():
            released = time.monotonic() - t_kill
            break
        time.sleep(0.02)
    with connect("db", "probe_admin") as a:
        backend = one(a, "select state || ' ' || coalesce(left(query, 40), '') from pg_stat_activity where pid = %s",
                      (server_pid,))
    v.note(f"[{form}] after SIGKILL of A: lock released after "
           f"{'never (40 s)' if released is None else f'{released:.2f}s'}; A's server backend now: {backend}")
    if form == "idle":
        v.check(released is not None and released < 1.0, "[idle] the lock goes at once with A's client connection")
    else:
        if released is not None and released < 1.0:
            v.check(True, "[running] the lock goes at once even while a statement ran")
        else:
            v.narrower(f"a client killed while its statement runs keeps the lock until that statement ends "
                       f"({'not within 40 s' if released is None else f'{released:.1f}s'}): Postgres notices the "
                       f"closed connection only when the statement returns")
    v.check(try_lock("tx"), f"[{form}] afterwards a client through the pool gets the lock")
v.done()
