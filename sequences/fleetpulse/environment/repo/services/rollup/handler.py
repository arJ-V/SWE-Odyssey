"""fp-rollup: runs every minute (rule fp-rollup-every-minute) and keeps readings_1h current.

Each run rolls up the hour in progress for every registered device and, during the first minutes
of an hour, the hour that has just ended.
"""

from __future__ import annotations

import hourly
from common import devices, log, timeutil

CLOSING_MINUTES = 5


def hours_to_roll(now: int) -> list[int]:
    current = timeutil.hour_start(now)
    if now - current < CLOSING_MINUTES * 60:
        return [current - 3600, current]
    return [current]


def handler(event, context):
    now = timeutil.now()
    hours = hours_to_roll(now)
    written = 0
    fleet = devices.all_devices()
    for device in fleet:
        for hour_ts in hours:
            written += hourly.roll(device["device_id"], hour_ts)
    log.event("rollup.run", devices=len(fleet), hours=[timeutil.iso(h) for h in hours], written=written)
    return {"devices": len(fleet), "hours": hours, "written": written}
