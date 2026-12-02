"""The system clock.

All code takes the time from here, never from time.time() or datetime.now(). In this account the
clock can be moved forward for testing: the `clock` item of the settings table holds an offset in
seconds that is added to the real time (docs/runbooks/test-clock.md). The offset is re-read at
most once a second.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from common import clients, config

ITEM = "clock"
_state = {"read_at": 0.0, "offset": 0.0}


def offset() -> float:
    real = time.time()
    if real - _state["read_at"] >= 1.0:
        _state["read_at"] = real
        try:
            item = clients.table(config.SETTINGS).get_item(Key={"name": ITEM}).get("Item") or {}
            _state["offset"] = float(item.get("offset_seconds", 0))
        except Exception:  # noqa: BLE001 - without the settings table the clock is the real clock
            _state["offset"] = 0.0
    return _state["offset"]


def now() -> float:
    """Epoch seconds, as a float."""
    return time.time() + offset()


def now_seconds() -> int:
    return int(now())


def now_ms() -> int:
    return int(now() * 1000)


def iso(epoch_seconds: float | None = None) -> str:
    """UTC ISO-8601 with a Z suffix, to the second."""
    moment = now() if epoch_seconds is None else epoch_seconds
    return datetime.fromtimestamp(int(moment), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text: str) -> int:
    """Epoch seconds of an ISO-8601 instant such as 2025-03-01T00:00:00Z. Raises ValueError."""
    if not isinstance(text, str) or len(text) < 20:
        raise ValueError(f"not an ISO-8601 instant: {text!r}")
    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError(f"instant without a time zone: {text!r}")
    return int(moment.timestamp())


def set_offset(seconds: float) -> None:
    clients.table(config.SETTINGS).put_item(Item={"name": ITEM, "offset_seconds": int(seconds)})
    _state["read_at"] = 0.0
