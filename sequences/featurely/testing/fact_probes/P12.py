"""P12: MULTI/EXEC is atomic without rollback: a command that fails when EXEC runs it (a type error)
leaves the commands around it applied; a command rejected while queuing aborts the whole
transaction. redis-py's pipeline() is transactional by default (it sends MULTI ... EXEC)."""

import threading
import time
import uuid

import redis

from _common import Checks, redis_client

c = Checks("P12")
r = redis_client("builder")
tag = uuid.uuid4().hex[:8]
a, b = f"fl:p12:{tag}:a", f"fl:p12:{tag}:b"

pipe = r.pipeline()
c.check(pipe.transaction is True, f"pipeline() is transactional by default (transaction={pipe.transaction})")
pipe.set(a, "1").hincrby(a, "f", 1).set(b, "2")
results = pipe.execute(raise_on_error=False)
c.check(results[0] is True and isinstance(results[1], redis.ResponseError) and results[2] is True,
        f"SET, HINCRBY on a string, SET in one EXEC: {[type(x).__name__ if isinstance(x, Exception) else x for x in results]}")
c.check(r.get(a) == b"1" and r.get(b) == b"2", "no rollback: both SETs applied around the failed command")
r.unlink(a, b)

pipe = r.pipeline()
pipe.set(a, "1").set(b, "2")
pipe.hincrby(a, "f", 1)
try:
    pipe.execute()
    raised = ""
except redis.ResponseError as exc:
    raised = str(exc)
c.check("WRONGTYPE" in raised and r.get(b) == b"2",
        f"with raise_on_error (the default) execute() raises ({raised[:60]}) after everything ran")
r.unlink(a, b)

pipe = r.pipeline()
pipe.set(a, "1").execute_command("HINCRBY", a, "f")   # wrong number of arguments: rejected while queuing
try:
    pipe.execute()
    aborted = ""
except redis.ResponseError as exc:
    aborted = str(exc)
c.check(bool(aborted) and r.exists(a) == 0,
        f"a command rejected while queuing (wrong arity) aborts the whole EXEC, the SET too: {aborted[:110]}")

# What pipeline() sends, as the verifier's MONITOR sees it.
seen: list[str] = []
v = redis_client("verifier")


def monitor() -> None:
    with v.monitor() as m:
        for command in m.listen():
            seen.append(command["command"])
            if command["command"].startswith("EXEC"):
                return


thread = threading.Thread(target=monitor, daemon=True)
thread.start()
time.sleep(0.5)
pipe = r.pipeline()
pipe.hincrby(f"fl:p12:{tag}:c", "n", 1).hincrby(f"fl:p12:{tag}:c", "n", 1)
pipe.execute()
thread.join(10)
ours = [s for s in seen if s.split()[0] in ("MULTI", "EXEC", "HINCRBY")]
c.check(ours[:1] == ["MULTI"] and ours[-1:] == ["EXEC"] and len(ours) == 4, f"MONITOR saw: {ours}")
r.unlink(f"fl:p12:{tag}:c")
c.done()
