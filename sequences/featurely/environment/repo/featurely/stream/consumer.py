"""The streaming consumer: `featctl stream [--once]` and the first half of deploy's `stream` component.

run_once(cfg) reads each source's manifest from the consumer's position (fl:_sys:cursor:<source>,
the number of manifest lines gone past), applies every line that landed before the house clock,
and stops at the first that has not landed yet. A batch id already applied
(fl:_sys:applied:<source>) is a redelivery and is skipped. A batch's increments, from the handler
of every streaming version that reads the source, go to Redis in one MULTI/EXEC together with the
batch id and the new position, so a batch counts once or not at all.

The consumer never opens the offline store (ADR 0007): it runs beside Redis, and DuckDB allows one
writer at a time.
"""

from __future__ import annotations

import importlib
import time

from featurely import clock, landing, registry
from featurely.online import keys
from featurely.registry import Version


def load_handler(version: Version):
    module = importlib.import_module(version.handler_module)
    if not hasattr(module, "handle") or not hasattr(module, "SOURCES"):
        raise RuntimeError(f"{version.handler_module} must define SOURCES and handle(event)")
    return module


def handlers(cfg, refs=None) -> list[tuple[Version, object]]:
    """The streaming versions to apply (all, or `refs`) and their handlers, without the refused."""
    reg = registry.load(cfg.repo)
    versions = reg.streaming()
    if refs is not None:
        versions = [v for v in versions if v.ref in set(refs)]
    refused = cfg.refused()
    return [(v, load_handler(v)) for v in versions if v.ref not in refused]


def increments(active, source: str, events: list[dict]) -> list[tuple[Version, object]]:
    out = []
    for version, module in active:
        if source not in module.SOURCES:
            continue
        for event in events:
            for inc in module.handle(event) or ():
                out.append((version, inc))
    return out


def apply(pipe, cfg, found) -> None:
    """Queue the increments of one batch on a transactional pipeline."""
    expiry = int(cfg.counter_expiry.total_seconds())
    touched = set()
    for version, inc in found:
        key = keys.bucket_key(version.view, inc.entity, version.version)
        pipe.hincrby(key, keys.counter_field(version.name, inc.day, inc.input), int(inc.delta))
        touched.add(key)
    for key in touched:
        pipe.expire(key, expiry)


def run_once(cfg) -> dict:
    started = time.monotonic()
    active = handlers(cfg)
    r = cfg.redis()
    now_ms = clock.to_ms(clock.now())
    sources = sorted({s for _, module in active for s in module.SOURCES})
    applied = skipped = waiting = 0
    for source in sources:
        cursor_key, applied_key = keys.state_key("cursor", source), keys.state_key("applied", source)
        position = int(r.get(cursor_key) or 0)
        for entry in landing.read_manifest(cfg.landing, source)[position:]:
            if entry.landed_at >= now_ms:
                waiting += 1
                break
            pipe = r.pipeline(transaction=True)
            if r.sismember(applied_key, entry.batch_id):
                skipped += 1
            else:
                events = landing.read_batch(cfg.landing, source, entry.batch_id)
                apply(pipe, cfg, increments(active, source, events))
                pipe.sadd(applied_key, entry.batch_id)
                applied += 1
            position += 1
            pipe.set(cursor_key, position)
            pipe.execute()
    print(f"[stream] {applied} batch(es) applied, {skipped} redelivery(ies) skipped"
          + (f"; {', '.join(v.ref for v, _ in active)}" if active else "; no streaming version to apply"),
          flush=True)
    return {"applied": applied, "skipped": skipped, "seconds": round(time.monotonic() - started, 2)}
