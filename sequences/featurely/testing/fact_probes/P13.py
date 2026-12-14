"""P13: redis-py (decode_responses off, the default) returns bytes; HMGET gives None for a missing
field; HINCRBY on a field holding a codec-encoded value (a tag byte and a binary payload) fails."""

import struct
import uuid

import redis

from _common import Checks, error_of, identity_url, redis_client

c = Checks("P13")
r = redis_client("builder")
key = f"fl:customer_core:p13_{uuid.uuid4().hex[:8]}"
encoded = b"I" + struct.pack(">q", 12)
r.hset(key, mapping={"customer_sessions_30d": encoded, "_ts": b"I" + struct.pack(">q", 1772409600000), "plain": 5})
value = r.hget(key, "customer_sessions_30d")
c.check(isinstance(value, bytes) and value == encoded, f"HGET returns bytes: {value!r}")
c.check(r.hget(key, "plain") == b"5", f"a plain integer comes back as bytes too: {r.hget(key, 'plain')!r}")
values = r.hmget(key, ["customer_sessions_30d", "missing_field"])
c.check(values[0] == encoded and values[1] is None, f"HMGET with a missing field: {values!r}")
c.check(r.hmget(key + "-absent", ["a"]) == [None], "HMGET on a missing key: [None]")
everything = r.hgetall(key)
c.check(all(isinstance(k, bytes) for k in everything), f"HGETALL keys are bytes: {sorted(everything)[:2]}")
error = error_of(lambda: r.hincrby(key, "customer_sessions_30d", 1))
c.check("not an integer" in error, f"HINCRBY on the codec-encoded field: {error}")
c.check(r.hincrby(key, "plain", 1) == 6, "HINCRBY on a plain integer field")
r.hset(key, "customer_avg_basket_30d", b"F" + struct.pack(">d", 4150.0))
decoded = redis.Redis.from_url(identity_url("builder"), decode_responses=True)
error = error_of(lambda: decoded.hget(key, "customer_avg_basket_30d"))
c.check("UnicodeDecodeError" in error, f"decode_responses=True on a float64 payload: {error[:90] or 'decoded'}")
r.unlink(key)
c.done()
