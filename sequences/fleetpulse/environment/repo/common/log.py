"""Structured log lines: one JSON object per line, so CloudWatch Logs Insights can filter on fields."""

from __future__ import annotations

import json
import time


def event(name: str, **fields) -> None:
    record = {"event": name, "at": round(time.time(), 3)}
    record.update(fields)
    print(json.dumps(record, default=str), flush=True)
