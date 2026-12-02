"""Structured log lines: one JSON object per line, so `aws logs tail` output can be filtered."""

from __future__ import annotations

import json
import sys
import time


def emit(level: str, message: str, **fields) -> None:
    record = {"level": level, "msg": message, "ts": round(time.time(), 3), **fields}
    print(json.dumps(record, default=str, sort_keys=True), file=sys.stdout, flush=True)


def info(message: str, **fields) -> None:
    emit("info", message, **fields)


def warning(message: str, **fields) -> None:
    emit("warning", message, **fields)


def error(message: str, **fields) -> None:
    emit("error", message, **fields)
