"""Event timestamps: ISO 8601 in UTC with milliseconds and a trailing Z (2026-03-09T14:07:31.512Z).

That form sorts as text in time order, which the index and the query rely on.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

_CANONICAL = re.compile(r"^\d{4}-(0\d|1[0-2])-([0-2]\d|3[01])T([01]\d|2[0-3]):[0-5]\d:[0-5]\d\.\d{3}Z$")


def format_ts(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def now_ts() -> str:
    return format_ts(datetime.now(timezone.utc))


def parse_ts(text: str) -> datetime:
    """Parse a timestamp (or a bare date, taken as midnight UTC)."""
    text = text.strip()
    if len(text) == 10:
        return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def normalize_ts(text: str) -> str:
    if _CANONICAL.match(text):
        date(int(text[:4]), int(text[5:7]), int(text[8:10]))     # raises ValueError for a day that does not exist
        return text
    return format_ts(parse_ts(text))


def date_of(ts: str) -> str:
    """The UTC date (YYYY-MM-DD) of a normalized timestamp."""
    return ts[:10]


def from_epoch(seconds: float) -> datetime:
    return datetime.fromtimestamp(float(seconds), tz=timezone.utc)


def days_between(first: str, last: str) -> list[str]:
    """Every date from `first` to `last` inclusive."""
    start, end = date.fromisoformat(first), date.fromisoformat(last)
    return [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
