"""The device registry: table `devices`, one item per device (device_id, model, site, registered_at)."""

from __future__ import annotations

import time

from common import aws, keys

_FOUND_TTL_SEC = 60
_found: dict[str, tuple[float, dict]] = {}


def _plain(item: dict) -> dict:
    return {name: next(iter(value.values())) for name, value in item.items()}


def get(device_id: str) -> dict | None:
    """The registry entry, or None for a device that is not registered. Misses are not cached,
    so a device can report as soon as it is registered."""
    cached = _found.get(device_id)
    if cached and time.monotonic() - cached[0] < _FOUND_TTL_SEC:
        return cached[1]
    item = aws.client("dynamodb").get_item(TableName=keys.DEVICE_TABLE, Key={"device_id": {"S": device_id}}).get("Item")
    if not item:
        return None
    device = _plain(item)
    _found[device_id] = (time.monotonic(), device)
    return device


def all_devices() -> list[dict]:
    ddb = aws.client("dynamodb")
    devices, start = [], None
    while True:
        page = ddb.scan(TableName=keys.DEVICE_TABLE, **({"ExclusiveStartKey": start} if start else {}))
        devices += [_plain(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(devices, key=lambda d: d["device_id"])
