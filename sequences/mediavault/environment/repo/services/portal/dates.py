"""Times in PortalAPI requests and answers.

The catalog keeps times as epoch seconds (docs/data-model.md). The portal answers with both: the
epoch number under the record's own name (`created_at`) and an ISO 8601 text in UTC beside it
(`created`), so that a browser can show one and a client can compare the other.

A time in a request (`created_from`, `created_to`, `since`) may be written

    2026-05-01                    midnight UTC at the start of that day
    2026-05-01T14:30:00Z          a moment in UTC (seconds optional, fractions ignored)
    2026-05-01T16:30:00+02:00     a moment with an offset
    1777646400                    epoch seconds

and anything else is refused with `400 bad_query`. A date without an offset is UTC, never the
caller's local time: the portal does not know it.
"""

from __future__ import annotations

import datetime as _dt
import re

from params import bad

_DAY = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_MOMENT = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[Tt ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,9})?)?"
                     r"(Z|z|[+-]\d{2}:?\d{2})?$")
_EPOCH = re.compile(r"^\d{1,12}$")

# Requests may name times between these years; anything outside is a typo, not a filter.
EARLIEST_YEAR, LATEST_YEAR = 2000, 2100


def _offset(text: str | None) -> _dt.timezone:
    if not text or text in ("Z", "z"):
        return _dt.timezone.utc
    sign = -1 if text[0] == "-" else 1
    digits = text[1:].replace(":", "")
    hours, minutes = int(digits[:2]), int(digits[2:])
    if hours > 23 or minutes > 59:
        raise ValueError("offset out of range")
    return _dt.timezone(sign * _dt.timedelta(hours=hours, minutes=minutes))


def parse(name: str, text: str) -> int:
    """Epoch seconds of a time given in a request; `400 bad_query` naming `name` otherwise."""
    text = text.strip()
    try:
        if _EPOCH.match(text):
            moment = _dt.datetime.fromtimestamp(int(text), _dt.timezone.utc)
        elif match := _DAY.match(text):
            year, month, day = (int(x) for x in match.groups())
            moment = _dt.datetime(year, month, day, tzinfo=_dt.timezone.utc)
        elif match := _MOMENT.match(text):
            year, month, day, hour, minute, second, offset = match.groups()
            moment = _dt.datetime(int(year), int(month), int(day), int(hour), int(minute), int(second or 0),
                                  tzinfo=_offset(offset))
        else:
            raise bad(name, "a date (2026-05-01), a time (2026-05-01T14:30:00Z) or epoch seconds")
    except (ValueError, OverflowError, OSError):
        raise bad(name, "not a real date or time") from None
    if not EARLIEST_YEAR <= moment.astimezone(_dt.timezone.utc).year < LATEST_YEAR:
        raise bad(name, f"between {EARLIEST_YEAR} and {LATEST_YEAR}")
    return int(moment.timestamp())


def iso(epoch: int | float | None) -> str | None:
    """`2026-05-01T14:30:00Z` for epoch seconds; None for None."""
    if epoch is None:
        return None
    return _dt.datetime.fromtimestamp(int(epoch), _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def stamped(view: dict, record: dict, *names: str) -> dict:
    """Copy each epoch attribute `<x>_at` of `record` into `view`, with its ISO text as `<x>`."""
    for name in names:
        value = record.get(name)
        if value is None:
            continue
        view[name] = value
        view[name[:-3] if name.endswith("_at") else name + "_iso"] = iso(value)
    return view
