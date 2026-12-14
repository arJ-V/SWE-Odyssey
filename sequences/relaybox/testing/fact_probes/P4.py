"""P4: now() is the start of the transaction on the host's real clock, unrelated to the platform
clock (platform.sim_clock): it does not move inside a transaction, and advancing the platform
clock does not change it."""

import datetime
import time

from _common import Checks, connect

c = Checks("P4")
with connect("builder") as conn:
    host = datetime.datetime.now(datetime.timezone.utc)
    first = conn.execute("SELECT now()").fetchone()[0]
    time.sleep(0.3)
    second, platform = conn.execute("SELECT now(), (SELECT now FROM platform.sim_clock)").fetchone()
    c.check(first == second, f"now() is constant in a transaction ({first} == {second})")
    c.check(abs((first - host).total_seconds()) < 60, f"now() {first} is the host's clock ({host:%Y-%m-%d %H:%M:%S})")
    c.check(abs((first - platform).total_seconds()) > 86400,
            f"the platform clock ({platform}) is unrelated to now(): {(first - platform).days} days apart")
    conn.rollback()
    moved = conn.execute("SELECT platform.clock_advance(interval '1 second')").fetchone()[0]
    after = conn.execute("SELECT now()").fetchone()[0]
    conn.commit()
    c.check(abs((after - host).total_seconds()) < 60 and abs((after - moved).total_seconds()) > 86400,
            f"advancing the platform clock to {moved} leaves now() at the host's time ({after})")
c.done()
