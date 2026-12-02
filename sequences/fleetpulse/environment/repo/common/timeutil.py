"""Time buckets. All times are UTC; a timestamp is epoch seconds."""

from __future__ import annotations

import time
from datetime import datetime, timezone


def now() -> int:
    return int(time.time())


def _utc(ts: float) -> datetime:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc)


def day(ts: float) -> str:
    """'2026-03-09'"""
    return _utc(ts).strftime("%Y-%m-%d")


def minute_label(ts: float) -> str:
    """'07:42'"""
    return _utc(ts).strftime("%H:%M")


def hour_label(ts: float) -> str:
    """'07'"""
    return _utc(ts).strftime("%H")


def minute_start(ts: float) -> int:
    return int(ts) - int(ts) % 60


def hour_start(ts: float) -> int:
    return int(ts) - int(ts) % 3600


def day_start(ts: float) -> int:
    return int(ts) - int(ts) % 86400


def date_path(ts: float) -> str:
    """'2026/03/09': the date part of an archive key."""
    return _utc(ts).strftime("%Y/%m/%d")


def iso(ts: float) -> str:
    return _utc(ts).strftime("%Y-%m-%dT%H:%M:%SZ")
