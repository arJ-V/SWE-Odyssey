"""Keys of the aggregate tables (docs/data-model.md).

readings_1m   pk = <device_id>#<YYYY-MM-DD>   sk = <HH:MM>#<metric>
readings_1h   pk = <device_id>#<YYYY-MM-DD>   sk = <HH>#<metric>
"""

from __future__ import annotations

from common import timeutil

MINUTE_TABLE = "readings_1m"
HOUR_TABLE = "readings_1h"
DEVICE_TABLE = "devices"
INCIDENT_TABLE = "incidents"


def partition(device_id: str, ts: float) -> str:
    return f"{device_id}#{timeutil.day(ts)}"


def minute_sort(ts: float, metric: str) -> str:
    return f"{timeutil.minute_label(ts)}#{metric}"


def hour_sort(ts: float, metric: str) -> str:
    return f"{timeutil.hour_label(ts)}#{metric}"


def metric_of(sort_key: str) -> str:
    return sort_key.split("#", 1)[1]
