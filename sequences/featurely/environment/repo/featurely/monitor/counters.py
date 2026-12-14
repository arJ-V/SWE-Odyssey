"""Check `counters`: each streaming version's counters against the landing area (ADR 0007).

A streaming version is as fresh as the consumer's position in every source its handler reads (the
handler module's `SOURCES`), so lag is measured per handler, not per store:

- `lines_behind`: manifest lines that landed before the moment measured (landed_at < t, the
  consumer's own test) past the consumer's cursor (`fl:_sys:cursor:<source>`), summed over the
  handler's sources; `oldest_waiting_minutes` the age of the earliest of them;
- `unapplied_batches`: batch ids of the lines the consumer has gone past that are not in its
  applied set (`fl:_sys:applied:<source>`): the consumer moves its cursor and records the batch in
  one transaction, so anything here was moved past by something else;
- `built_off_lock`: the version's build record (`fl:_sys:built:<ref>`, written by featctl when it
  rebuilds the counters) against the lock's latest record: deploy rebuilds a version whose
  definition or slot changed, so a difference is a rebuild that did not happen (or a refused
  version);
- `entities_today`: entities with a counter of the version on the current UTC day, at the slot the
  lock records.

Store-wide, `key_format_off` compares `fl:_sys:key_format` with the encoder's `KEY_FORMAT` (ADR 0003):
deploy's online component migrates the store when they differ.

The check never opens the offline store: like the consumer, it may run beside Redis.
"""

from __future__ import annotations

import json

from featurely import clock, landing
from featurely.monitor import metrics, scan
from featurely.monitor.context import Context
from featurely.online import keys
from featurely.stream import consumer

CHECK = "counters"


def handler_sources(version) -> tuple[str, ...]:
    return tuple(consumer.load_handler(version).SOURCES)


def source_lag(ctx: Context, r, source: str) -> dict:
    """The consumer's position in one source: lines behind, the oldest waiting line, unapplied ids."""
    entries = landing.read_manifest(ctx.cfg.landing, source)
    position = int(r.get(keys.state_key("cursor", source)) or 0)
    at_ms = clock.to_ms(ctx.at)
    waiting = [e for e in entries[position:] if e.landed_at < at_ms]
    applied = {scan.text(m) for m in (r.smembers(keys.state_key("applied", source)) or set())}
    passed = {e.batch_id for e in entries[:position]}
    return {
        "source": source,
        "position": position,
        "lines": len(entries),
        "behind": len(waiting),
        "oldest_ms": min((e.landed_at for e in waiting), default=None),
        "unapplied": sorted(passed - applied),
    }


def built_record(r, ref: str) -> dict | None:
    raw = r.get(keys.state_key("built", ref))
    if raw is None:
        return None
    try:
        data = json.loads(scan.text(raw))
    except ValueError:
        return {"unreadable": scan.text(raw)}
    return data if isinstance(data, dict) else {"unreadable": scan.text(raw)}


def built_differs(record, built: dict | None) -> str:
    """Why the build record is not the lock's latest record ('' when it is)."""
    if built is None:
        return "no build record"
    if "unreadable" in built:
        return "the build record is not JSON"
    if str(built.get("sha256")) != record.sha256:
        return f"built under {str(built.get('sha256'))[:12]}, the lock records {record.sha256[:12]}"
    if (built.get("slot") or None) != (record.slot.as_dict() if record.slot else None):
        return "built at another slot than the lock records"
    return ""


def entities_today(ctx: Context, r, version, slot, found: scan.ViewScan) -> tuple[int, int]:
    """(entities with a counter today at the slot, counter keys of the version not at their slot)."""
    day = clock.utc_day(clock.to_ms(ctx.at))
    mine = {item: key for item, key in found.counters.items() if item[1] == version.version}
    owned, unowned = scan.owned(mine, lambda entity: slot.counters_at(entity, day, "")[0])
    requests = [(owned[item], [slot.counters_at(item[0], day, name)[1] for name in version.inputs])
                for item in sorted(owned)]
    rows = scan.hmget_many(r, requests) if requests else []
    return sum(1 for row in rows if any(v is not None for v in row)), unowned


def measure_version(ctx: Context, r, version, scans: dict) -> list[metrics.Measurement]:
    ref = version.ref
    try:
        sources = handler_sources(version)
    except Exception as exc:  # a handler that does not import is itself the finding
        why = f"handler {version.handler_module} does not load ({type(exc).__name__}: {exc})"
        return [metrics.missing(CHECK, m.name, ref, why) for m in metrics.of_check(CHECK) if m.scope != "store"]
    lags = [source_lag(ctx, r, source) for source in sources]
    behind = sum(lag["behind"] for lag in lags)
    oldest = min((lag["oldest_ms"] for lag in lags if lag["oldest_ms"] is not None), default=None)
    detail = ", ".join(f"{lag['source']} {lag['position']}/{lag['lines']}" for lag in lags)
    out = [metrics.Measurement(CHECK, "lines_behind", ref, behind, f"cursor/lines: {detail}")]
    minutes = 0.0 if oldest is None else round((clock.to_ms(ctx.at) - oldest) / 60000.0, 2)
    out.append(metrics.Measurement(CHECK, "oldest_waiting_minutes", ref, minutes))
    unapplied = [f"{lag['source']}:{b}" for lag in lags for b in lag["unapplied"]]
    out.append(metrics.Measurement(CHECK, "unapplied_batches", ref, len(unapplied),
                                   ", ".join(unapplied[:5]) + (" ..." if len(unapplied) > 5 else "")))
    record = ctx.lock.get(ref)
    if record is None or record.slot is None or record.slot.counters is None:
        why = "no counters slot in registry/registry.lock"
        out.append(metrics.missing(CHECK, "built_off_lock", ref, why))
        out.append(metrics.missing(CHECK, "entities_today", ref, why))
        return out
    why = built_differs(record, built_record(r, ref))
    out.append(metrics.Measurement(CHECK, "built_off_lock", ref, 1 if why else 0, why))
    if version.view not in scans:
        scans[version.view] = scan.scan_view(r, version.view, ctx.spec.online_limit)
    count, unowned = entities_today(ctx, r, version, record.slot, scans[version.view])
    note = f"{unowned} counter key(s) of the version are not at the slot of the id they decode to" if unowned else ""
    out.append(metrics.Measurement(CHECK, "entities_today", ref, count, note))
    return out


def measure_store(r) -> list[metrics.Measurement]:
    raw = r.get(keys.state_key("key_format"))
    if raw is None:
        return [metrics.missing(CHECK, "key_format_off", None, "the store records no key format")]
    recorded = scan.text(raw)
    off = recorded != str(keys.KEY_FORMAT)
    return [metrics.Measurement(CHECK, "key_format_off", None, 1 if off else 0,
                                f"store {recorded}, encoder {keys.KEY_FORMAT}" if off else "")]


def measure(ctx: Context) -> list[metrics.Measurement]:
    r = ctx.redis()
    out = measure_store(r)
    scans: dict[str, scan.ViewScan] = {}
    for version in ctx.versions("streaming"):
        out.extend(measure_version(ctx, r, version, scans))
    return out
