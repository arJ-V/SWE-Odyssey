"""The landing area (ADR 0005, docs/landing.md): the store's only input.

    $FEATURELY_LANDING/<source>/manifest.jsonl          one line per landed batch, appended
    $FEATURELY_LANDING/<source>/batches/<batch_id>.jsonl the batch's events, one JSON object per line

A manifest line is {"seq", "batch_id", "landed_at", "events"}: `seq` is the producer's batch
sequence number, `landed_at` the instant the batch landed (epoch milliseconds, UTC).
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

from featurely import clock
from featurely.errors import LandingError, UsageError

SOURCES = ("orders", "refunds", "sessions", "support")


@dataclasses.dataclass(frozen=True)
class ManifestLine:
    source: str
    line: int          # 1-based position in the manifest
    seq: int
    batch_id: str
    landed_at: int     # epoch ms
    events: int


# The accounts service's family-plan membership changes (ADR 0012) land like the event services'
# batches, under the same protocol. No feature is computed from them (featurely.entities reads them):
# SOURCES are the sources features read, ALL_SOURCES everything the landing area holds.
ACCOUNTS = "accounts"
ALL_SOURCES = SOURCES + (ACCOUNTS,)


def manifest_path(landing: Path, source: str) -> Path:
    return Path(landing) / source / "manifest.jsonl"


def batch_path(landing: Path, source: str, batch_id: str) -> Path:
    return Path(landing) / source / "batches" / f"{batch_id}.jsonl"


def read_manifest(landing: Path, source: str) -> list[ManifestLine]:
    path = manifest_path(landing, source)
    if not path.is_file():
        return []
    lines = []
    with open(path, encoding="utf-8") as handle:
        for number, text in enumerate(handle, start=1):
            if not text.strip():
                continue
            try:
                entry = json.loads(text)
                lines.append(ManifestLine(source, number, int(entry["seq"]), str(entry["batch_id"]),
                                          int(entry["landed_at"]), int(entry.get("events", 0))))
            except (ValueError, KeyError) as exc:
                raise LandingError(f"{path}:{number}: not a manifest line ({exc})") from None
    return lines


def replay(landing: Path, source: str, upto: int) -> list[ManifestLine]:
    """The batches a consumer that has gone past the first `upto` manifest lines has applied, in
    landing order, for replaying them (`featctl stream --rebuild`). A redelivery repeats the manifest
    line of a batch that has already landed and is not replayed again."""
    out: list[ManifestLine] = []
    for entry in read_manifest(landing, source)[:upto]:
        if out and entry.batch_id == out[-1].batch_id and entry.seq == out[-1].seq:
            continue
        out.append(entry)
    return out


def read_batch(landing: Path, source: str, batch_id: str) -> list[dict]:
    path = batch_path(landing, source, batch_id)
    try:
        with open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]
    except FileNotFoundError:
        raise LandingError(f"{source} batch {batch_id} is in the manifest but {path} does not exist") from None


def ls(cfg, source: str | None = None) -> list[str]:
    """`featctl landing ls`: one line per manifest line."""
    sources = [source] if source else list(ALL_SOURCES)
    for name in sources:
        if name not in ALL_SOURCES:
            raise UsageError(f"unknown source {name!r}; sources: {', '.join(ALL_SOURCES)}")
    out = []
    now = clock.to_ms(clock.now())
    for name in sources:
        for entry in read_manifest(cfg.landing, name):
            state = "landed" if entry.landed_at < now else "not yet landed"
            out.append(f"{name:9} {entry.line:5} seq {entry.seq:5}  {entry.batch_id:28} "
                       f"{clock.iso(clock.from_ms(entry.landed_at))}  {entry.events:5} event(s)  {state}")
    return out


def show(cfg, batch_id: str) -> list[str]:
    """`featctl landing show BATCH_ID`: the manifest lines and the events of one batch."""
    for name in ALL_SOURCES:
        entries = [e for e in read_manifest(cfg.landing, name) if e.batch_id == batch_id]
        if entries:
            out = [f"{name} batch {batch_id}"]
            out += [f"  manifest line {e.line}: seq {e.seq}, landed {clock.iso(clock.from_ms(e.landed_at))}"
                    for e in entries]
            out += [json.dumps(event, sort_keys=True) for event in read_batch(cfg.landing, name, batch_id)]
            return out
    raise UsageError(f"no batch {batch_id!r} in {cfg.landing}")
