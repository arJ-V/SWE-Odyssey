"""Doubles and fixtures for the monitor's tests: an in-process online store, an offline store with runs
written as the materializer writes them, a landing area, and an SDK double, on fixture customers d_NNNN.

FakeRedis has the commands the monitor and the SDK use (hashes, strings, sets, SCAN with Redis' glob
for the patterns the encoder builds, non-transactional pipelines). Keys and fields are always built
with featurely.online.keys, as the store's own writers build them, so the fixtures follow the
encoder wherever it goes.
"""

from __future__ import annotations

import datetime as dt
import fnmatch
import json

from featurely import clock, policy, registry
from featurely.offline import db, runs
from featurely.online import codec, keys

UTC = dt.timezone.utc
SESSIONS = "customer_sessions_30d@1"       # lag 30m, ttl 48h, policy zero
DAYS = "customer_days_since_last_order@2"  # lag 3h, ttl 48h, policy constant 365
BASKET = "customer_avg_basket_30d@1"       # float64, policy constant
ZONES = "zone_orders_today@1"              # streaming, reads orders


def ids(first: int, last: int) -> list[str]:
    return [f"d_{n:04d}" for n in range(first, last + 1)]


def _b(value) -> bytes:
    return value if isinstance(value, bytes) else str(value).encode()


class FakePipe:
    def __init__(self, redis) -> None:
        self.redis, self.calls = redis, []

    def __getattr__(self, name):
        def queue(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return self
        return queue

    def execute(self):
        out = [getattr(self.redis, name)(*args, **kwargs) for name, args, kwargs in self.calls]
        self.calls = []
        return out


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[bytes, object] = {}
        self.scans: list[str] = []

    # hashes
    def hset(self, key, field=None, value=None, mapping=None):
        target = self.data.setdefault(_b(key), {})
        for f, v in ({field: value} if mapping is None else mapping).items():
            target[_b(f)] = _b(v)
        return 1

    def hget(self, key, field):
        return (self.data.get(_b(key)) or {}).get(_b(field))

    def hmget(self, key, fields, *more):
        names = list(fields) if isinstance(fields, (list, tuple)) else [fields, *more]
        target = self.data.get(_b(key)) or {}
        return [target.get(_b(f)) for f in names]

    def hgetall(self, key):
        return dict(self.data.get(_b(key)) or {})

    def hkeys(self, key):
        return list((self.data.get(_b(key)) or {}).keys())

    def hexists(self, key, field) -> bool:
        return _b(field) in (self.data.get(_b(key)) or {})

    def hdel(self, key, *fields):
        target = self.data.get(_b(key)) or {}
        return sum(1 for f in fields if target.pop(_b(f), None) is not None)

    def hincrby(self, key, field, amount=1):
        target = self.data.setdefault(_b(key), {})
        target[_b(field)] = _b(int(target.get(_b(field), b"0")) + int(amount))
        return int(target[_b(field)])

    # strings and sets
    def get(self, key):
        value = self.data.get(_b(key))
        return value if isinstance(value, bytes) else None

    def set(self, key, value):
        self.data[_b(key)] = _b(value)
        return True

    def sadd(self, key, *members):
        target = self.data.setdefault(_b(key), set())
        before = len(target)
        target.update(_b(m) for m in members)
        return len(target) - before

    def smembers(self, key):
        return set(self.data.get(_b(key)) or set())

    def sismember(self, key, member) -> bool:
        return _b(member) in (self.data.get(_b(key)) or set())

    def scard(self, key) -> int:
        return len(self.data.get(_b(key)) or set())

    def expire(self, key, seconds):
        return True

    # keys
    def scan_iter(self, match=None, count=None):
        self.scans.append(match)
        for key in sorted(self.data):
            if match is None or fnmatch.fnmatchcase(key.decode("utf-8", "surrogateescape"), match):
                yield key

    def pipeline(self, transaction=True):
        return FakePipe(self)


class FakeClient:
    """The SDK's two reads the drift check uses, over a dict of unfilled values."""

    def __init__(self, values: dict[str, dict[str, object]], views: dict[str, list[str]]) -> None:
        self.registry = registry.load()
        self.values, self.views = values, views

    def entities(self, view: str) -> list[str]:
        return sorted(self.views.get(view, []))

    def get(self, entity_ids, refs, *, fill: bool = True):
        out = {}
        for entity in entity_ids:
            row = {}
            for ref in refs:
                value = (self.values.get(entity) or {}).get(ref)
                row[ref] = policy.fill(self.registry.version(ref), value) if fill else value
            out[entity] = row
        return out


# --- the offline store ------------------------------------------------------------------------------

def day(n: int, hour: int = 0, minute: int = 0) -> dt.datetime:
    """January 2026, day n, as aware UTC."""
    return dt.datetime(2026, 1, n, hour, minute, tzinfo=UTC)


def add_run(cfg, ref: str, cutoff: dt.datetime, values: dict[str, object], *, sha: str | None = None,
            lock=None) -> None:
    """A run of `ref` at `cutoff` holding `values` (entity -> value, None a NULL value), recorded in
    meta.runs as the offline materializer records it; its definition hash is the lock's unless `sha`."""
    version = registry.load(cfg.repo).version(ref)
    if sha is None:
        from featurely.monitor import lockfile
        sha = (lock or lockfile.load(cfg.repo)).record(ref).sha256
    naive = clock.to_naive_utc(cutoff)
    lag, ttl = version.lag_delta or dt.timedelta(0), version.ttl_delta
    con = db.connect(cfg)
    try:
        db.ensure_schema(con)
        runs.ensure_table(con, version)
        con.execute(f"DELETE FROM {version.table} WHERE as_of = ?", [naive])
        con.executemany(f"INSERT INTO {version.table} VALUES (?, ?, ?)", [(e, naive, v) for e, v in values.items()])
        con.execute("DELETE FROM meta.runs WHERE ref = ? AND as_of = ?", [ref, naive])
        con.execute("INSERT INTO meta.runs VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [ref, naive, naive + dt.timedelta(minutes=10), sha, len(values), naive + lag,
                     None if ttl is None else naive + ttl])
    finally:
        con.close()


def load_online(r, ref: str, cutoff: dt.datetime, values: dict[str, object]) -> None:
    """Write `values` of `ref` and the run's cutoff into the online store, as the online serializer does."""
    version = registry.load().version(ref)
    stamp = codec.encode_int(clock.to_ms(cutoff))
    for entity, value in values.items():
        r.hset(keys.online_key(version.view, entity, version.version),
               mapping={keys.value_field(version.name): codec.encode(value, version.dtype),
                        keys.cutoff_field(version.name): stamp})


# --- the landing area ---------------------------------------------------------------------------------

def land(landing, source: str, batch_id: str, seq: int, landed: dt.datetime, events: list[dict]) -> None:
    folder = landing / source / "batches"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{batch_id}.jsonl").write_text("".join(json.dumps(e, sort_keys=True) + "\n" for e in events),
                                              encoding="utf-8")
    with open(landing / source / "manifest.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"seq": seq, "batch_id": batch_id, "landed_at": clock.to_ms(landed),
                                 "events": len(events)}) + "\n")


def order(event_id: str, zone: str, at: dt.datetime, customer: str = "d_0001") -> dict:
    return {"event_id": event_id, "type": "order_placed", "order_id": f"o_{event_id}", "customer_id": customer,
            "zone_id": zone, "time_ms": clock.to_ms(at), "amount_minor": 2500}
