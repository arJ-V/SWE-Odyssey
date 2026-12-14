"""P11: SCAN MATCH takes glob patterns (*, ?, [...], with \\ to escape), so a pattern made from an id
that contains one of them matches other customers' keys; and SCAN can return a key more than once
(when the keyspace shrinks between calls), so its results must be de-duplicated."""

import time
import uuid

from _common import Checks, redis_client

c = Checks("P11")
r = redis_client("builder", db=5)
tag = uuid.uuid4().hex[:6]
base = f"fl:st:p11_{tag}:"
ids = ["c_7001", "c_70012", "c_700*", "c_700[1]", "c_700?", "c_7001:2"]
for entity in ids:
    r.hset(base + entity, "x", 1)


def scan(pattern: str) -> list[str]:
    return sorted({k.decode()[len(base):] for k in r.scan_iter(match=pattern, count=1000)})


got = scan(base + "c_700*")
c.check(got == sorted(ids), f"MATCH {base}c_700* (from the id 'c_700*'): {got}")
got = scan(base + "c_700[1]")
c.check(got == ["c_7001"], f"MATCH ...c_700[1] (from the id 'c_700[1]'): {got} (a character class, not the id)")
got = scan(base + "c_700?")
c.check(got == sorted(["c_7001", "c_700*", "c_700?"]), f"MATCH ...c_700? (from the id 'c_700?'): {got}")
got = scan(base + "c_7001*")
c.check(got == ["c_7001", "c_70012", "c_7001:2"], f"MATCH ...c_7001* (prefix of an owner's id): {got}")
got = scan(base + "c_700\\[1\\]")
c.check(got == ["c_700[1]"], f"escaped with backslashes, MATCH ...c_700\\[1\\]: {got}")
for entity in ids:
    r.unlink(base + entity)

# Duplicates: start a SCAN over many keys, delete most of them so the table shrinks (Redis resizes a
# table below 10% fill in its cron), continue. Only the bucket at the cursor when the table shrinks
# can give duplicates, so a run gives a few at most and some give none: try up to 15 times.
v = redis_client("verifier", db=6)
v.flushdb()
duplicates_seen = 0
for attempt in range(1, 16):
    prefix = f"fl:p11dup{attempt}:"
    pipe = v.pipeline(transaction=False)
    for i in range(20_000):
        pipe.set(f"{prefix}{i}", 1)
    pipe.execute()
    seen: list[bytes] = []
    cursor, calls = 0, 0
    while True:
        cursor, batch = v.scan(cursor=cursor, count=100)
        seen += batch
        calls += 1
        if calls == 40 + 7 * attempt:   # part way: remove all but 200 keys, let the table shrink
            pipe = v.pipeline(transaction=False)
            for i in range(200, 20_000):
                pipe.unlink(f"{prefix}{i}")
            pipe.execute()
            time.sleep(1.2)
        if cursor == 0:
            break
    duplicates = len(seen) - len(set(seen))
    c.note(f"attempt {attempt}: {len(seen)} keys returned, {len(set(seen))} distinct ({duplicates} duplicates)")
    v.flushdb()
    if duplicates:
        duplicates_seen = duplicates
        break
c.check(duplicates_seen > 0, f"SCAN returned a key more than once ({duplicates_seen} duplicates)")
c.done()
