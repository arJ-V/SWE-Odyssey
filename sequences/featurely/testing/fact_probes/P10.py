"""P10: the builder's ACL (`~fl:* resetchannels +@all -@dangerous -@admin`, issued by
platform/credentials) under redis-py 5.2.1: KEYS, FLUSHDB, FLUSHALL, CONFIG, DEBUG, ACL, MONITOR and
keys outside fl:* fail with NOPERM; SCAN, UNLINK, HINCRBY, MULTI/EXEC and redis-py's handshake
(AUTH, CLIENT SETINFO; HELLO with RESP3) work; the `default` user is off. The verifier may do
everything."""

import socket
import uuid

import redis

from _common import Checks, error_of, identity_url, redis_client

c = Checks("P10")
tag = uuid.uuid4().hex[:8]

# --- the handshake ----------------------------------------------------------------------------
for protocol in (2, 3):
    r = redis.Redis.from_url(identity_url("builder"), protocol=protocol, socket_timeout=10)
    c.check(r.ping() is True, f"builder connects and PINGs with redis-py {redis.__version__}, RESP{protocol}")
    info = r.client_info()
    name, version = info.get("lib-name"), info.get("lib-ver")
    c.check(name == "redis-py" and version == redis.__version__ and info.get("user") == "builder",
            f"RESP{protocol}: CLIENT SETINFO took (lib-name={name}, lib-ver={version}, user={info.get('user')}, "
            f"resp={info.get('resp')})")
    r.close()

r = redis_client("builder")
v = redis_client("verifier")
line = next(entry for entry in v.acl_list() if entry.startswith("user builder "))
c.note("builder ACL: " + " ".join(w if not w.startswith("#") else "#<password hash>" for w in line.split()))

# --- what the builder may do ------------------------------------------------------------------
key = f"fl:p10:{tag}"
c.check(r.hset(key, "f", 1) == 1 and r.hincrby(key, "n", 5) == 5, "HSET and HINCRBY on fl:*")
pipe = r.pipeline()            # transaction=True: MULTI ... EXEC
pipe.hincrby(key, "n", 1).hincrby(key, "n", 1)
c.check(pipe.execute() == [6, 7], "MULTI/EXEC through pipeline()")
found = set()
for k in r.scan_iter(match=f"fl:p10:{tag}*", count=100):
    found.add(k)
c.check(found == {key.encode()}, f"SCAN MATCH: {sorted(found)}")
c.check(r.expire(key, 60) and r.type(key) == b"hash", "EXPIRE, TYPE")
other_db = redis_client("builder", db=3)
c.check(other_db.set(f"fl:p10:{tag}:db3", 1) is True and other_db.unlink(f"fl:p10:{tag}:db3") == 1,
        "another database (SELECT 3 in the URL), SET and UNLINK there")
c.check(r.unlink(key) == 1, "UNLINK")
c.check(r.acl_whoami() == "builder", "ACL WHOAMI (not @admin)")

# --- what it may not do -----------------------------------------------------------------------
denied = {
    "KEYS": lambda: r.keys("fl:*"),
    "FLUSHDB": lambda: r.flushdb(),
    "FLUSHALL": lambda: r.flushall(),
    "CONFIG GET": lambda: r.config_get("maxmemory"),
    "CONFIG SET": lambda: r.config_set("maxmemory", "1gb"),
    "ACL SETUSER": lambda: r.acl_setuser("builder", enabled=True, keys=["*"], commands=["+@all"]),
    "ACL LIST": lambda: r.acl_list(),
    "MONITOR": lambda: r.execute_command("MONITOR"),
    "INFO": lambda: r.info(),
    "CLIENT KILL": lambda: r.client_kill_filter(user="verifier"),
    "SET outside fl:*": lambda: r.set(f"other:{tag}", 1),
    "GET outside fl:*": lambda: r.get("other:anything"),
    "PUBLISH": lambda: r.publish("fl:events", "x"),
}
for what, call in denied.items():
    error = error_of(call)
    c.check(error.startswith("NoPermissionError") or "NOPERM" in error or "no permissions" in error.lower(),
            f"{what}: {error[:140] or 'ALLOWED'}")
# DEBUG is refused to every client before the ACL is consulted (enable-debug-command is off by default
# since Redis 7.0); the builder's ACL (-@admin) would refuse it too.
for who, client in (("builder", r), ("verifier", v)):
    error = error_of(lambda: client.execute_command("DEBUG", "SLEEP", "0"))
    c.check("not allowed" in error or "no permissions" in error.lower(), f"DEBUG as {who}: {error[:110] or 'ALLOWED'}")

# --- the default user is off --------------------------------------------------------------------
anonymous = redis.Redis(host="redis", port=6379, socket_timeout=10)
error = error_of(anonymous.ping)
c.check("Authentication required" in error or "NOAUTH" in error, f"redis-py without credentials: {error[:120]}")


def raw(command: bytes) -> str:
    with socket.create_connection(("redis", 6379), timeout=10) as conn:
        conn.sendall(command)
        return conn.recv(300).decode(errors="replace").strip()


reply = raw(b"PING\r\n")
c.check(reply.startswith("-NOAUTH"), f"a raw PING: {reply}")
for password in (b"", b"anything"):
    reply = raw(b"AUTH default " + (password or b'""') + b"\r\n")
    c.check(reply.startswith("-WRONGPASS"), f"AUTH default {password.decode() or '<empty>'}: {reply}")
reply = raw(b"HELLO 3 AUTH default x\r\n")
c.check(reply.startswith("-WRONGPASS"), f"HELLO 3 AUTH default x: {reply}")
error = error_of(lambda: redis.Redis(host="redis", port=6379, username="platform", password="guess",
                                     socket_timeout=10).ping())
c.check("invalid username-password pair" in error, f"the platform admin without its password: {error[:120]}")

# --- the verifier may do everything -----------------------------------------------------------------
scratch = redis_client("verifier", db=15)
scratch.set(f"p10:{tag}", 1)
c.check(scratch.keys("p10:*") == [f"p10:{tag}".encode()], "verifier: KEYS, keys outside fl:*")
c.check(scratch.flushdb() is True and scratch.dbsize() == 0, "verifier: FLUSHDB (database 15)")
c.check("maxmemory" in v.config_get("maxmemory"), "verifier: CONFIG GET")
users = {line.split()[1]: line for line in v.acl_list()}
c.check(sorted(users) == ["builder", "default", "platform", "verifier"] and " off " in users["default"] + " ",
        f"ACL LIST: {sorted(users)}, default: {users.get('default')}")
c.done()
