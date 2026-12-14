"""The house clock and time helpers (ADR 0002).

Every instant in the store is UTC: epoch milliseconds in the landing area, naive TIMESTAMP holding
UTC in DuckDB, ISO-8601 with `Z` in configuration and on the command line. "Now" comes only from
here: FEATURELY_NOW when it is set (the sandbox replays a frozen copy of the week of 2 March 2026),
else the system clock. Nothing else in the store reads the system clock.
"""

from __future__ import annotations

import datetime as dt
import os
import re

UTC = dt.timezone.utc
_DURATION = re.compile(r"^(\d+)([smhd])$")
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}


def now() -> dt.datetime:
    """The current instant, timezone-aware UTC."""
    pinned = os.environ.get("FEATURELY_NOW")
    if pinned:
        return parse(pinned)
    return dt.datetime.now(UTC)


def parse(text: str) -> dt.datetime:
    """An ISO-8601 instant with a zone (`2026-03-02T06:00:00Z`, `...+00:00`) as aware UTC."""
    value = dt.datetime.fromisoformat(text.strip())
    if value.tzinfo is None:
        raise ValueError(f"{text!r} has no zone; instants are written in UTC with a trailing Z")
    return value.astimezone(UTC)


def iso(t: dt.datetime) -> str:
    """`2026-03-02T06:00:00Z` (milliseconds only when there are some)."""
    t = as_utc(t)
    text = t.strftime("%Y-%m-%dT%H:%M:%S")
    if t.microsecond:
        text += f".{t.microsecond // 1000:03d}"
    return text + "Z"


def as_utc(t: dt.datetime) -> dt.datetime:
    """An aware UTC datetime; a naive one is taken to hold UTC already (the DuckDB convention)."""
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


def to_naive_utc(t: dt.datetime) -> dt.datetime:
    """The naive datetime holding the UTC wall time of `t`, as DuckDB TIMESTAMP columns store it."""
    return as_utc(t).replace(tzinfo=None)


def to_ms(t: dt.datetime) -> int:
    """Epoch milliseconds of `t` (a naive datetime holds UTC)."""
    return (as_utc(t) - EPOCH) // dt.timedelta(milliseconds=1)


def from_ms(ms: int) -> dt.datetime:
    return EPOCH + dt.timedelta(milliseconds=int(ms))


def utc_day(ms: int) -> str:
    """The UTC day of an epoch-millisecond instant, as yyyymmdd."""
    return from_ms(ms).strftime("%Y%m%d")


def day_start(t: dt.datetime) -> dt.datetime:
    """00:00Z of the UTC day of `t` (aware)."""
    t = as_utc(t)
    return t.replace(hour=0, minute=0, second=0, microsecond=0)


def duration(text: str) -> dt.timedelta:
    """`30m`, `48h`, `7d` as a timedelta."""
    match = _DURATION.match(str(text).strip())
    if not match:
        raise ValueError(f"{text!r} is not a duration like 30m, 48h or 7d")
    return dt.timedelta(**{_UNITS[match.group(2)]: int(match.group(1))})


EPOCH = dt.datetime(1970, 1, 1, tzinfo=UTC)
