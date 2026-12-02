"""Timestamps. Everything stored or sent is UTC, ISO-8601, microseconds, with a trailing Z."""

from datetime import datetime, timezone

FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


def now_iso():
    return datetime.now(timezone.utc).strftime(FORMAT)


def to_iso(moment):
    return moment.astimezone(timezone.utc).strftime(FORMAT)


def parse_iso(text):
    """A stored timestamp back as an aware datetime."""
    return datetime.strptime(text, FORMAT).replace(tzinfo=timezone.utc)
