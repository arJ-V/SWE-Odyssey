"""P11: fresh server connections (graders of PS-05, PS-08).

SET lock_timeout through crateline_tx on several server connections (left there, P3b); RECONNECT
crateline_tx on the admin console (as the verifier, admin_users); every server connection of the
pool afterwards is new and shows the default lock_timeout. Also: RECONNECT while a server
connection is in a transaction closes it only once released; and KILL, the fallback.
"""

import time

from _common import Verdict, admin, connect, one, pool_row

v = Verdict("P11")


def server_pids() -> set:
    return {r["remote_pid"] for r in admin("SHOW SERVERS") if r["database"] == "crateline_tx"}


conns = [connect("tx") for _ in range(6)]
for c in conns:
    c.execute("begin")
    c.execute("select 1")
for c in conns:
    c.execute("commit")
with connect("tx") as c:
    for _ in range(12):
        c.execute("set lock_timeout = '2s'")
dirty = []
with connect("tx") as c:
    for _ in range(12):
        dirty.append(one(c, "show lock_timeout"))
v.note(f"before RECONNECT, SHOW lock_timeout on successive server connections: {dirty}")
v.check("2s" in dirty, "a session SET stays on server connections")

busy = conns[0]
busy.execute("begin")
busy_pid = one(busy, "select pg_backend_pid()")
old = server_pids()
admin("RECONNECT crateline_tx")
time.sleep(0.3)
v.check(busy_pid in server_pids(), "RECONNECT leaves a server connection in a transaction alone until it is released")
busy.execute("commit")
time.sleep(0.3)
v.check(busy_pid not in server_pids(), "then it is closed")
for c in conns:
    c.close()

with connect("tx") as c:
    time.sleep(2)  # min_pool_size refills while a client is connected
    seen = []
    for _ in range(15):
        seen.append(one(c, "select current_setting('lock_timeout') || ' ' || pg_backend_pid()"))
new_pids = {int(s.split()[1]) for s in seen}
v.check(not (new_pids & old) and all(s.startswith("0 ") for s in seen),
        f"after RECONNECT every server connection is new with the default lock_timeout: {sorted(set(seen))[:6]}")

with connect("tx") as c:
    c.execute("select 1")
    admin("KILL crateline_tx")
    t = time.monotonic()
    try:
        c.execute("select 1")
        killed_client = "client kept"
    except Exception as exc:  # noqa: BLE001
        killed_client = f"client dropped ({type(exc).__name__})"
admin("RESUME crateline_tx")
with connect("tx") as c:
    time.sleep(2)
    back = pool_row()
v.note(f"KILL crateline_tx: {killed_client}; after RESUME and 2 s with a client: sv_idle={back.get('sv_idle')}")
v.done()
