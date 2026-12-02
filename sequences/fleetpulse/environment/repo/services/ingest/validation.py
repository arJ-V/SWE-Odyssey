"""Validation of one reading. `check` returns None for a valid reading, otherwise a reason code:

    malformed        not an object, or device_id / ts / metrics missing or of the wrong type
    unknown_device   the device is not in the registry
    model_disabled   the device's model is switched off in configuration
    bad_timestamp    the timestamp is in the future (beyond max_future_sec)
    unknown_metric   a metric that the registry does not list
    out_of_range     a value outside the metric's valid range
"""

from __future__ import annotations

from common import config, devices
from metrics_table import RANGES


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check(reading, now: float) -> str | None:
    if not isinstance(reading, dict):
        return "malformed"
    device_id, ts, metrics = reading.get("device_id"), reading.get("ts"), reading.get("metrics")
    if not isinstance(device_id, str) or not _number(ts) or ts <= 0 or not isinstance(metrics, dict) or not metrics:
        return "malformed"
    if not all(isinstance(name, str) and _number(value) for name, value in metrics.items()):
        return "malformed"
    device = devices.get(device_id)
    if device is None:
        return "unknown_device"
    if config.model(device["model"]).get("enabled", "true") != "true":
        return "model_disabled"
    if ts > now + config.setting_int("max_future_sec", 120):
        return "bad_timestamp"
    for name, value in metrics.items():
        if name not in RANGES:
            return "unknown_metric"
        low, high = RANGES[name]
        if not low <= value <= high:
            return "out_of_range"
    return None


def to_record(reading: dict, now: float) -> dict:
    """The stream record for a valid reading (common/stream.py)."""
    return {"device_id": reading["device_id"], "model": devices.get(reading["device_id"])["model"],
            "ts": int(reading["ts"]), "metrics": dict(reading["metrics"]), "received_at": round(now, 3)}
