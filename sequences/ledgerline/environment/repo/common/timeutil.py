"""Timestamps: UTC, second precision, ISO 8601 with a Z suffix (2026-01-14T09:30:00Z)."""

from __future__ import annotations

import datetime as dt
import time

FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime(FORMAT)


def parse_iso(text: str) -> dt.datetime:
    return dt.datetime.strptime(text, FORMAT).replace(tzinfo=dt.timezone.utc)


def epoch() -> int:
    return int(time.time())


def epoch_of(text: str) -> int:
    return int(parse_iso(text).timestamp())


def utc_today() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


def iso_of(moment: dt.datetime) -> str:
    return moment.astimezone(dt.timezone.utc).strftime(FORMAT)
