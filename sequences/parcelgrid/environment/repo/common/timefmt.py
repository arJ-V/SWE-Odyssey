"""Event times as people read them."""

from __future__ import annotations


def clock_utc(occurred_at: str) -> str:
    """`HH:MM` (UTC) of an event time such as 2025-03-10T09:41:07Z."""
    return occurred_at[11:16]
