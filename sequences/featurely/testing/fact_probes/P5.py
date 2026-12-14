"""P5: Python's datetime.fromtimestamp(x) and a naive datetime's .timestamp() use the process's local
zone (TZ=America/Chicago); datetime.fromisoformat keeps a written offset, and dropping it with
.replace(tzinfo=None) keeps the wall time, not the instant."""

import datetime as dt
import os
import time

from _common import Checks

os.environ["TZ"] = "America/Chicago"
time.tzset()
c = Checks("P5")
local = dt.datetime.fromtimestamp(1772416800)
c.check(local == dt.datetime(2026, 3, 1, 20, 0), f"fromtimestamp(1772416800) = {local} (02:00Z as Chicago wall time)")
utc = dt.datetime.fromtimestamp(1772416800, dt.timezone.utc)
c.check(utc == dt.datetime(2026, 3, 2, 2, 0, tzinfo=dt.timezone.utc), f"fromtimestamp(..., timezone.utc) = {utc}")
naive = dt.datetime(2026, 3, 2, 2, 0).timestamp()
c.check(naive == 1772416800 + 6 * 3600, f"naive 2026-03-02 02:00 .timestamp() = {naive:.0f} (read as Chicago time)")
written = dt.datetime.fromisoformat("2026-02-19T18:40:00-06:00")
c.check(written.utcoffset() == dt.timedelta(hours=-6), f"fromisoformat keeps the offset: {written.isoformat()}")
dropped = written.replace(tzinfo=None)
instant = written.astimezone(dt.timezone.utc).replace(tzinfo=None)
c.check(dropped == dt.datetime(2026, 2, 19, 18, 40) and instant == dt.datetime(2026, 2, 20, 0, 40),
        f".replace(tzinfo=None) gives {dropped}; the UTC instant is {instant}")
z = dt.datetime.fromisoformat("2026-03-02T06:00:00Z")
c.check(z.tzinfo is not None and z.utcoffset() == dt.timedelta(0), f"fromisoformat accepts 'Z' (3.11+): {z.isoformat()}")
c.done()
