"""The erasure log: $FEATURELY_HOME/erasures/log.jsonl, one line per erasure run (ADR 0012).

    {"request": "PRIV-2291", "subject": "<digest>", "at": "2026-03-02T09:14:00Z",
     "removed": {"landing": 41, "offline": 212, "online": 3, "artifacts": 17}, "remaining": 0}

The log is what the privacy team asks for when it closes a request: which request ran, when, and
what it removed. It never holds the customer's id. `subject` is a digest of the id, so that a later
`--verify` of the same id can name the request it belongs to; the digest is salted with the store's
name, never published, and is not a way back to the id for anyone without it.

The landing area keeps its own trace, a tombstone per rewritten batch (featurely.entities.erasure.
landing), because batch files are otherwise never rewritten (ADR 0005).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from featurely import clock
from featurely.errors import UsageError

LOG = Path("erasures") / "log.jsonl"
REQUEST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SALT = b"featurely-erasure\x00"


def digest(entity_id: str) -> str:
    return hashlib.sha256(_SALT + entity_id.encode("utf-8")).hexdigest()


def check_request(request: str) -> str:
    """A request id as the privacy team issues them (PRIV-2291): letters, digits, `.`, `_`, `-`."""
    if not REQUEST.match(request or ""):
        raise UsageError(f"{request!r} is not a request id (letters, digits, '.', '_' and '-', e.g. PRIV-2291)")
    return request


def path(cfg) -> Path:
    return cfg.home / LOG


def record(cfg, request: str, entity_id: str, removed: dict[str, int], remaining: int) -> dict:
    """Append one run's line and return it."""
    entry = {"request": check_request(request), "subject": digest(entity_id), "at": clock.iso(clock.now()),
             "removed": dict(sorted(removed.items())), "remaining": int(remaining)}
    target = path(cfg)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
    return entry


def entries(cfg) -> list[dict]:
    target = path(cfg)
    if not target.is_file():
        return []
    with open(target, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def requests_for(cfg, entity_id: str) -> list[dict]:
    """The log's lines for this id, oldest first."""
    wanted = digest(entity_id)
    return [e for e in entries(cfg) if e.get("subject") == wanted]
