"""P14: HINCRBYFLOAT accumulates in long double, so a float counter in Redis and the same sum in
Python float64 (or DuckDB DOUBLE) disagree: sum 0.1 ten thousand times."""

import uuid

from _common import Checks, redis_client

c = Checks("P14")
r = redis_client("builder")
key = f"fl:st:p14:{uuid.uuid4().hex[:8]}"
pipe = r.pipeline(transaction=False)
for _ in range(10_000):
    pipe.hincrbyfloat(key, "x", 0.1)
pipe.execute()
stored = r.hget(key, "x").decode()
python = 0.0
for _ in range(10_000):
    python += 0.1
c.check(float(stored) != python, f"Redis holds {stored}; Python float64 gives {python!r}")
c.check(abs(float(stored) - 1000) < abs(python - 1000), "Redis's long double sum is closer to 1000")
r.unlink(key)
c.done()
