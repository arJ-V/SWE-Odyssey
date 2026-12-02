"""How events become the bytes of a lake object.

An object is JSON lines, one event per line with sorted keys, ordered by (ts, id), gzip-compressed.
Large parts are compressed in members of MEMBER_EVENTS events that are concatenated, so a part
never needs two full copies in memory while it is written. The bytes depend only on the events:
the same events always give the same object, and therefore the same sha256.
"""

from __future__ import annotations

import gzip
import hashlib
import json

MEMBER_EVENTS = 100


def order(events: list[dict]) -> list[dict]:
    return sorted(events, key=lambda event: (event["ts"], event["id"]))


def line(event: dict) -> bytes:
    return (json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def encode(events: list[dict]) -> bytes:
    ordered = order(events)
    if not ordered:
        return gzip.compress(b"", compresslevel=6, mtime=0)
    members = []
    for start in range(0, len(ordered), MEMBER_EVENTS):
        chunk = b"".join(line(event) for event in ordered[start:start + MEMBER_EVENTS])
        members.append(gzip.compress(chunk, compresslevel=6, mtime=0))
    return b"".join(members)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def decode(data: bytes) -> list[dict]:
    """The events of a whole object held in memory."""
    return [json.loads(text) for text in gzip.decompress(data).splitlines() if text.strip()]
