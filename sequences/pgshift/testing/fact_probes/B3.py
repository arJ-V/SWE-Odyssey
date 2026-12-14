"""B3: a password change on db reaches the replica within 10 s (the identity hook's wait).

The builder's password is changed on db to a new random value (kept in memory) and the time until
the replica accepts it is measured, five times; then the run's password is restored.
"""

import os
import secrets
import time

import psycopg
from psycopg import sql

from _common import Verdict, connect, conninfo

v = Verdict("B3")
original = os.environ["PW_BUILDER"]
times = []
for _ in range(5):
    new = secrets.token_hex(16)
    with connect("db", "probe_admin") as a:
        a.execute(sql.SQL("alter role builder password {}").format(sql.Literal(new)))
        t0 = time.monotonic()
    while time.monotonic() - t0 < 20:
        try:
            info = conninfo("replica", "builder") | {"password": new}
            psycopg.connect(**info, connect_timeout=3).close()
            break
        except psycopg.OperationalError:
            time.sleep(0.05)
    times.append(round(time.monotonic() - t0, 2))
with connect("db", "probe_admin") as a:
    a.execute(sql.SQL("alter role builder password {}").format(sql.Literal(original)))
v.note(f"seconds until the replica accepted the new password: {times}")
v.check(max(times) < 10, f"under 10 s every time (worst {max(times)} s; the 1 s apply delay is most of it)")
time.sleep(2)
v.done()
