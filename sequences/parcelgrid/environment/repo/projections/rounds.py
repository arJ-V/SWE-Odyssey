"""Rebuilds work in rounds (docs/adr/0004-projections.md).

pg-rebuilder gives every rebuild function a deadline in `options["deadline"]`. A function that
is not finished when the deadline has passed stops where it is and returns `{"complete": False}`;
it is then called again, and because rebuilds are idempotent it simply goes on from what is
still to do. A big table therefore costs more rounds, never one call that runs for too long.
"""

from __future__ import annotations

import time


def out_of_time(options: dict | None) -> bool:
    """Has this round's deadline passed? (Never, when the caller gave none.)"""
    deadline = (options or {}).get("deadline")
    return deadline is not None and time.monotonic() >= deadline
