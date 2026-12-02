"""The subcommands of bin/shipctl, one module each: register(subparsers) and a run function."""

from __future__ import annotations

import json
import sys


def emit(value, as_json: bool, text) -> None:
    """Print `value` as JSON, or the lines `text(value)` yields."""
    if as_json:
        print(json.dumps(value, indent=1, sort_keys=True, default=str))
    else:
        for line in text(value):
            print(line)


def fail(message: str, code: int = 1) -> int:
    print(f"shipctl: {message}", file=sys.stderr)
    return code
