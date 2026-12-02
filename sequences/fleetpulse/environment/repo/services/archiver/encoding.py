"""How a reading is written to the archive: the stream record as compact JSON."""

from __future__ import annotations

import json


def encode(reading: dict) -> bytes:
    return json.dumps(reading, separators=(",", ":"), sort_keys=True).encode()
