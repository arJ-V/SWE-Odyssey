"""`featctl stream --rebuild REF`, and the second half of deploy's `stream` component.

rebuild(cfg, ref) recomputes one streaming version's counters from the landing area: it removes
the version's fields from every counter hash of its view, then replays, with that version's handler
only, every batch the consumer has gone past (featurely.landing.replay), one transaction per batch.
Other versions' counters and the consumer's position are left as they are.
"""

from __future__ import annotations

import time

from featurely import landing, registry
from featurely.errors import UsageError
from featurely.online import keys
from featurely.stream import consumer


def clear(cfg, version) -> int:
    """Remove the version's counter fields; the number of hashes touched."""
    r = cfg.redis()
    touched = 0
    for pattern in keys.view_patterns(version.view):
        for key in r.scan_iter(match=pattern, count=1000):
            decoded = keys.decode_key(key)
            if not decoded or decoded.kind != "counters" or decoded.view != version.view \
                    or decoded.version != version.version:
                continue
            fields = [f for f in r.hkeys(key) if (keys.parse_counter_field(f) or ("",))[0] == version.name]
            if fields:
                r.hdel(key, *fields)
                touched += 1
    return touched


def rebuild(cfg, ref: str) -> dict:
    started = time.monotonic()
    version = registry.load(cfg.repo).version(ref)
    if version.mode != "streaming":
        raise UsageError(f"{ref} is not a streaming version")
    if version.ref in cfg.refused():
        raise UsageError(f"{ref} is refused: its definition or slot differs from registry/registry.lock")
    active = [(version, consumer.load_handler(version))]
    r = cfg.redis()
    cleared = clear(cfg, version)
    batches = 0
    for source in active[0][1].SOURCES:
        position = int(r.get(keys.state_key("cursor", source)) or 0)
        for entry in landing.replay(cfg.landing, source, position):
            found = consumer.increments(active, source, landing.read_batch(cfg.landing, source, entry.batch_id))
            if found:
                pipe = r.pipeline(transaction=True)
                consumer.apply(pipe, cfg, found)
                pipe.execute()
            batches += 1
    print(f"[stream] rebuilt {ref}: {cleared} hash(es) cleared, {batches} batch(es) replayed", flush=True)
    return {"ref": ref, "batches": batches, "seconds": round(time.monotonic() - started, 2)}
