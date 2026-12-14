"""Erasure in the landing area: batch files rewritten without the customer's events (ADR 0012).

Batch files are otherwise never rewritten (ADR 0005): erasure is the one exception, and it leaves a
trace. For each batch it rewrites (and each request whose customer it held), the source's tombstone
file `$FEATURELY_LANDING/<source>/erasures.jsonl` gets one line:

    {"request": "PRIV-2291", "batch_id": "orders-20260216-0530", "removed": 3, "at": "2026-03-02T09:14:00Z"}

naming the request, never the customer. Manifest lines are left as they are: `events` stays the
count the producer delivered, so a batch whose file holds fewer events than its manifest line says
has a tombstone that explains the difference.

An event is the customer's when its `customer_id` is the id, exactly. The accounts source's events
name a second customer, the plan's owner (`owner_id`): such an event is the member's record of its
own membership and stays when the owner is erased (docs/runbooks/erasure.md).

The landing area is rewritten first, before the stores computed from it: a deploy that runs between
two steps of an erasure (a rebuild replays the landing area, ADR 0007) cannot bring the customer back.
The events the offline job has ingested are also in raw.events, which the offline step erases.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from featurely import clock, landing
from featurely.entities.erasure.found import Found

TOMBSTONES = "erasures.jsonl"


def _forms(entity_id: str) -> tuple[str, ...]:
    """The id as it can appear in a batch file's text: as is, and JSON-escaped (non-ASCII, quotes)."""
    escaped = json.dumps(entity_id)[1:-1]
    return (entity_id,) if escaped == entity_id else (entity_id, escaped)


def _split(path: Path, ids: set[str]) -> tuple[list[str], dict[str, int]] | None:
    """(the lines to keep, as they are in the file; per id, how many of its events the file holds),
    or None for a file whose text holds none of the ids. One read of the file for any number of ids."""
    text = path.read_text(encoding="utf-8")
    if not any(form in text for entity_id in ids for form in _forms(entity_id)):
        return None
    keep, removed = [], {}
    for line in text.splitlines(keepends=True):
        if line.strip():
            event = json.loads(line)
            customer = event.get("customer_id") if isinstance(event, dict) else None
            if customer in ids:
                removed[customer] = removed.get(customer, 0) + 1
                continue
        keep.append(line)
    return keep, removed


def batch_files(root: Path):
    """(source, batch id, path) of every batch file in the landing area."""
    for source in landing.ALL_SOURCES:
        directory = Path(root) / source / "batches"
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.jsonl")):
            yield source, path.stem, path


def scan_many(root: Path, ids) -> dict[str, list[Found]]:
    """Per id, the batch files that hold its events and how many each holds: one pass over the
    landing area, whatever the number of ids."""
    ids = set(ids)
    out: dict[str, list[Found]] = {entity_id: [] for entity_id in ids}
    for source, batch_id, path in batch_files(root):
        split = _split(path, ids)
        for entity_id, n in sorted((split or (None, {}))[1].items()):
            out[entity_id].append(Found("landing", f"{source}/batches/{batch_id}.jsonl", n))
    return out


def redact_many(root: Path, requests: dict[str, str]) -> dict[str, list[Found]]:
    """Rewrite every batch file without the events of the ids in `requests` (id -> request), in one
    pass: atomically, every other line byte for byte, the file's mode kept; a tombstone per
    rewritten batch and request."""
    ids = set(requests)
    out: dict[str, list[Found]] = {entity_id: [] for entity_id in ids}
    at = clock.iso(clock.now())
    for source, batch_id, path in batch_files(root):
        split = _split(path, ids)
        if not split or not split[1]:
            continue
        keep, removed = split
        partial = path.with_name(path.name + ".erasing")
        with open(partial, "w", encoding="utf-8") as handle:
            handle.writelines(keep)
        shutil.copymode(path, partial)
        os.replace(partial, path)
        by_request: dict[str, int] = {}
        for entity_id, n in removed.items():
            by_request[requests[entity_id]] = by_request.get(requests[entity_id], 0) + n
            out[entity_id].append(Found("landing", f"{source}/batches/{batch_id}.jsonl", n))
        with open(Path(root) / source / TOMBSTONES, "a", encoding="utf-8") as handle:
            for request, n in sorted(by_request.items()):
                handle.write(json.dumps({"request": request, "batch_id": batch_id, "removed": n, "at": at},
                                        sort_keys=True) + "\n")
    return out


def scan(root: Path, entity_id: str) -> list[Found]:
    """The batch files that hold the customer's events, and how many each holds."""
    return scan_many(root, {entity_id})[entity_id]


def redact(root: Path, entity_id: str, request: str) -> list[Found]:
    """redact_many() for one customer."""
    return redact_many(root, {entity_id: request})[entity_id]


def tombstones(root: Path, source: str) -> list[dict]:
    """The source's tombstone lines, oldest first."""
    path = Path(root) / source / TOMBSTONES
    if not path.is_file():
        return []
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]
