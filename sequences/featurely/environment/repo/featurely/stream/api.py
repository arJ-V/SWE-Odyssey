# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; it ships with the tool, and the tool's own copy is the one
# that runs in production.
"""The streaming handler API (ADR 0007).

A streaming feature version has one handler module, featurely/stream/handlers/<name>_v<k>.py,
which imports nothing but this module and defines

    SOURCES = ("orders",)                  # the landing sources it reads
    def handle(event: dict) -> list[Increment]

handle() maps one landed event to counter increments: (entity, UTC day, input, delta). The consumer
adds them to the version's counters, field <name>|<yyyymmdd>|<input> of the entity's counter hash in
the version's view, all of a batch's increments in one transaction.
"""

from __future__ import annotations

import datetime as _dt
import re as _re
from typing import NamedTuple

_TEST_ACCOUNT = _re.compile(r"^c_99\d{4}(:|$)")
_EPOCH = _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc)


class Increment(NamedTuple):
    entity: str
    day: str        # yyyymmdd, UTC
    input: str
    delta: int


def increment(entity: str, day: str, input_name: str, delta: int = 1) -> Increment:
    return Increment(str(entity), str(day), str(input_name), int(delta))


def utc_day(ms: int) -> str:
    """The UTC day of an epoch-millisecond instant, yyyymmdd."""
    return (_EPOCH + _dt.timedelta(milliseconds=int(ms))).strftime("%Y%m%d")


def is_test(customer_id: str) -> bool:
    """Internal test accounts (c_99NNNN), which no feature counts."""
    return bool(_TEST_ACCOUNT.match(customer_id or ""))
