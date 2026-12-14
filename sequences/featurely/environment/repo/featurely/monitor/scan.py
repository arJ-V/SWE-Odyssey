"""Reading the online store for the monitor: SCANs of a view and pipelined reads of slots.

The monitor finds the entities of a view the way every reader of the store does (ADR 0003): a SCAN
with the encoder's view patterns (`keys.view_patterns`), each key taken apart by `keys.decode_key`.
A key counts for a version only when it is the key the version's slot gives for the entity the key
decodes to: what a reader of that entity finds. A key that decodes to an entity whose slot is
elsewhere is counted as not owned (a reader looking up that entity never reads it).

The store's user may not run KEYS (on-call.md): SCAN only, with a COUNT hint. Reads go in pipelines
of `CHUNK` commands, never in a transaction: the monitor only reads.
"""

from __future__ import annotations

import dataclasses

from featurely.online import keys

CHUNK = 2000
SCAN_COUNT = 1000


@dataclasses.dataclass
class ViewScan:
    """The keys of one view, by kind: entity id (and version, for counters) -> key, as found."""

    view: str
    values: dict[str, bytes] = dataclasses.field(default_factory=dict)
    counters: dict[tuple[str, int], bytes] = dataclasses.field(default_factory=dict)
    truncated: bool = False
    foreign: int = 0      # keys under the view's patterns that decode_key does not take for this view

    @property
    def entities(self) -> set[str]:
        return set(self.values) | {entity for entity, _ in self.counters}


def _text(key) -> str:
    return key.decode("utf-8", "surrogateescape") if isinstance(key, bytes) else str(key)


def scan_view(r, view: str, limit: int | None = None) -> ViewScan:
    """Every key of `view`; stops taking keys of a kind (truncated=True) after `limit` of them."""
    out = ViewScan(view)
    seen: set[bytes] = set()
    for pattern in keys.view_patterns(view):
        for key in r.scan_iter(match=pattern, count=SCAN_COUNT):
            raw = key if isinstance(key, bytes) else str(key).encode()
            if raw in seen:
                continue
            seen.add(raw)
            decoded = keys.decode_key(raw)
            if not decoded or decoded.view != view or not decoded.entity_id:
                out.foreign += 1
                continue
            if decoded.kind == "values":
                if limit is not None and len(out.values) >= limit:
                    out.truncated = True
                    continue
                out.values.setdefault(decoded.entity_id, raw)
            elif decoded.kind == "counters":
                if limit is not None and len(out.counters) >= limit:
                    out.truncated = True
                    continue
                out.counters.setdefault((decoded.entity_id, int(decoded.version or 1)), raw)
            else:
                out.foreign += 1
    return out


def owned(found: dict, slot_key) -> tuple[dict, int]:
    """The entries of `found` (entity, or (entity, version), -> key) whose key is the one
    `slot_key(entity)` gives, and how many were not."""
    kept, unowned = {}, 0
    for item, key in found.items():
        entity = item[0] if isinstance(item, tuple) else item
        if slot_key(entity) == _text(key):
            kept[item] = key
        else:
            unowned += 1
    return kept, unowned


def hmget_many(r, requests: list[tuple[object, list[str]]]) -> list[list[bytes | None]]:
    """HMGET of each (key, fields), pipelined in chunks; the raw values in request order."""
    out: list[list[bytes | None]] = []
    for start in range(0, len(requests), CHUNK):
        pipe = r.pipeline(transaction=False)
        for key, fields in requests[start:start + CHUNK]:
            pipe.hmget(key, fields)
        out.extend(pipe.execute())
    return out


def text(value) -> str | None:
    if value is None:
        return None
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
