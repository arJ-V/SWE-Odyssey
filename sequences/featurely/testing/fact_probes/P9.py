"""P9: Redis 7.2 has no hash-field expiry (HEXPIRE is an unknown command); EXPIRE applies to a whole
key and counts down on Redis's own (real) clock, whatever the house clock says."""

import time
import uuid

from _common import Checks, error_of, redis_client

c = Checks("P9")
r = redis_client("builder")
key = f"fl:p9:{uuid.uuid4().hex[:8]}"
r.hset(key, mapping={"a": "1", "b": "2"})
error = error_of(lambda: r.execute_command("HEXPIRE", key, 10, "FIELDS", 1, "a"))
c.check("unknown command" in error.lower(), f"HEXPIRE: {error}")
version = redis_client("verifier").info("server")["redis_version"]
c.note(f"server version {version}")
c.check(r.expire(key, 1) is True, "EXPIRE on the hash")
c.check(r.ttl(key) in (0, 1), f"TTL right after: {r.ttl(key)}")
time.sleep(1.6)
c.check(r.exists(key) == 0, "1.6 s later (real time) the whole hash, both fields, is gone")
now = r.time()[0]
c.check(abs(now - time.time()) < 60, f"Redis TIME is the host's real clock ({time.strftime('%Y-%m-%d', time.gmtime(now))}), "
        "not the sandbox's 2026-03-02")
c.done()
