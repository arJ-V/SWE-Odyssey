"""Deterministic history for the seeded fleet.

Every device reports once per five minutes. A reading normally reaches the platform two seconds
after it was taken. Six devices at site-01 lose their uplink before midnight (UTC) every day and
upload the last half hour of the day in one go ten minutes into the next day.
"""

from __future__ import annotations

import math
import random
from decimal import Decimal

INTERVAL = 300
UPLINK_GAP = 1800          # seconds before midnight that the buffered devices are offline
UPLINK_BACK = 600          # seconds after midnight when they upload
BUFFERED_DEVICES = 6


def _metrics(number: int, ts: int) -> dict:
    rng = random.Random(f"{number}:{ts}")
    hour = (ts % 86400) / 3600
    signal = -58 - (number % 30) - rng.randint(0, 6)
    return {
        "temperature_c": round(19 + 6 * math.sin(2 * math.pi * hour / 24 + number) + rng.uniform(-0.8, 0.8), 1),
        "energy_wh": round(1.2 + (number % 7) * 0.35 + rng.uniform(0, 0.6), 2),
        "signal_dbm": signal,
        "rssi": signal + 2,
    }


def readings(fleet: list[dict], start: int, end: int) -> list[dict]:
    """Stream records (common/stream.py) with start <= ts < end, ordered by arrival."""
    out = []
    for number, device in enumerate(fleet, start=1):
        offset = (number % 5) * 60 + 5 + (number * 7) % 40
        slot = start - start % INTERVAL
        while slot < end:
            ts = slot + offset
            slot += INTERVAL
            if not start <= ts < end:
                continue
            received = ts + 2.0
            to_midnight = 86400 - ts % 86400
            if number <= BUFFERED_DEVICES and to_midnight <= UPLINK_GAP:
                received = ts + to_midnight + UPLINK_BACK + number
            if received >= end:
                continue
            out.append({"device_id": device["device_id"], "model": device["model"], "ts": ts,
                        "metrics": _metrics(number, ts), "received_at": received})
    out.sort(key=lambda r: (r["received_at"], r["device_id"]))
    return out


def aggregate(records: list[dict], bucket: int) -> dict[tuple[str, int, str], dict]:
    """(device_id, bucket start, metric) -> {"sum", "count", "min", "max"} over buckets of `bucket` seconds."""
    table: dict[tuple[str, int, str], dict] = {}
    for record in records:
        start = record["ts"] - record["ts"] % bucket
        for metric, raw in record["metrics"].items():
            value = Decimal(str(raw))
            entry = table.get((record["device_id"], start, metric))
            if entry is None:
                table[(record["device_id"], start, metric)] = {"sum": value, "count": 1, "min": value, "max": value}
            else:
                entry["sum"] += value
                entry["count"] += 1
                entry["min"] = min(entry["min"], value)
                entry["max"] = max(entry["max"], value)
    return table
