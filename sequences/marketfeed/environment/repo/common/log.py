"""One-line JSON logs, so a function's log group can be filtered by field."""

from __future__ import annotations

import json
import sys


def emit(event: str, **fields) -> None:
    record = {"event": event, **fields}
    sys.stdout.write(json.dumps(record, default=str, separators=(",", ":")) + "\n")
    sys.stdout.flush()
