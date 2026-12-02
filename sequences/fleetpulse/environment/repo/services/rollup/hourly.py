"""Builds one hour of readings_1h for a device from its minute items.

An hour item carries `sum` and `count` over the hour's minutes, and `min` / `max` for the metrics
whose hourly list asks for them. It is written whole, so rolling an hour up again replaces it.
"""

from __future__ import annotations

from decimal import Decimal

from common import aws, keys, timeutil
from metrics_table import HOUR


def minute_items(device_id: str, hour_ts: int) -> list[dict]:
    label = timeutil.hour_label(hour_ts)
    arguments = dict(
        TableName=keys.MINUTE_TABLE, KeyConditionExpression="pk = :pk AND sk BETWEEN :first AND :last",
        ExpressionAttributeValues={":pk": {"S": keys.partition(device_id, hour_ts)},
                                   ":first": {"S": f"{label}:00#"}, ":last": {"S": f"{label}:59#~"}})
    items, start = [], None
    while True:
        page = aws.client("dynamodb").query(**arguments, **({"ExclusiveStartKey": start} if start else {}))
        items += page.get("Items", [])
        start = page.get("LastEvaluatedKey")
        if not start:
            return items


def _number(item: dict, name: str) -> Decimal | None:
    return Decimal(item[name]["N"]) if name in item else None


def roll(device_id: str, hour_ts: int) -> int:
    """Roll one hour up. Returns the number of hour items written (0 when the hour has no minutes)."""
    by_metric: dict[str, list[dict]] = {}
    for item in minute_items(device_id, hour_ts):
        by_metric.setdefault(keys.metric_of(item["sk"]["S"]), []).append(item)
    written = 0
    for metric, minutes in sorted(by_metric.items()):
        aggregations = HOUR.get(metric)
        if not aggregations:
            continue
        item = {
            "pk": {"S": keys.partition(device_id, hour_ts)}, "sk": {"S": keys.hour_sort(hour_ts, metric)},
            "device_id": {"S": device_id}, "metric": {"S": metric}, "hour_ts": {"N": str(hour_ts)},
            "sum": {"N": str(sum(_number(m, "sum") or 0 for m in minutes))},
            "count": {"N": str(sum(_number(m, "count") or 0 for m in minutes))},
            "minutes": {"N": str(len(minutes))}, "rolled_at": {"N": str(timeutil.now())},
        }
        if "min" in aggregations:
            lows = [v for v in (_number(m, "min") for m in minutes) if v is not None]
            if lows:
                item["min"] = {"N": str(min(lows))}
        if "max" in aggregations:
            highs = [v for v in (_number(m, "max") for m in minutes) if v is not None]
            if highs:
                item["max"] = {"N": str(max(highs))}
        aws.client("dynamodb").put_item(TableName=keys.HOUR_TABLE, Item=item)
        written += 1
    return written
