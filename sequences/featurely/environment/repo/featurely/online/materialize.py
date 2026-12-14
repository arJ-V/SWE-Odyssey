"""The online serializer: `featctl materialize --online` and deploy's `online` component.

run_online(cfg, refs=None) loads, for every online batch version, the run in force at the house
clock (featurely.offline.runs.in_force) into the version's view: each entity's value under the
feature's field, and the run's cutoff under the hash's cutoff field. Keys and fields come from
featurely.online.keys, values from featurely.online.codec. Redis expiry is garbage collection only
(featurely.yaml, online.view_expiry; ADR 0003).
"""

from __future__ import annotations

import time

from featurely import clock, registry
from featurely.errors import UsageError
from featurely.offline import db, runs
from featurely.online import codec, keys

BATCH = 2000


def run_online(cfg, refs=None) -> dict:
    started = time.monotonic()
    reg = registry.load(cfg.repo)
    versions = reg.online_batch()
    if refs is not None:
        wanted = set(refs)
        unknown = wanted - {v.ref for v in versions}
        if unknown:
            raise UsageError(f"not an online batch version: {', '.join(sorted(unknown))}")
        versions = [v for v in versions if v.ref in wanted]
    refused = cfg.refused()
    versions = [v for v in versions if v.ref not in refused]
    now = clock.now()
    expiry = int(cfg.view_expiry.total_seconds())
    r = cfg.redis()
    written = {}
    con = db.connect(cfg, read_only=True)
    try:
        for version in versions:
            cutoff = runs.in_force(con, version, now)
            if cutoff is None:
                print(f"[online] {version.ref}: no run in force at {clock.iso(now)}", flush=True)
                written[version.ref] = 0
                continue
            rows = con.execute(f"SELECT entity_id, value FROM {version.table} WHERE as_of = ?", [cutoff]).fetchall()
            stamp = codec.encode_int(clock.to_ms(cutoff))
            for start in range(0, len(rows), BATCH):
                pipe = r.pipeline(transaction=False)
                for entity_id, value in rows[start:start + BATCH]:
                    key = keys.online_key(version.view, entity_id, version.version)
                    pipe.hset(key, mapping={keys.value_field(version.name): codec.encode(value, version.dtype),
                                            keys.cutoff_field(version.name): stamp})
                    pipe.expire(key, expiry)
                pipe.execute()
            written[version.ref] = len(rows)
            print(f"[online] {version.ref}: run {clock.iso(cutoff)}, {len(rows)} entities", flush=True)
    finally:
        con.close()
    return {"written": written, "seconds": round(time.monotonic() - started, 2)}
