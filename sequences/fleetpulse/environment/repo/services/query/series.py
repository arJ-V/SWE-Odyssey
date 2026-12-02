"""Reads aggregate items and turns them into the points of a series."""

from __future__ import annotations

from decimal import Decimal

from common import aws, keys, timeutil


def _query(table: str, partition: str, first: str, last: str) -> list[dict]:
    arguments = dict(TableName=table, KeyConditionExpression="pk = :pk AND sk BETWEEN :first AND :last",
                     ExpressionAttributeValues={":pk": {"S": partition}, ":first": {"S": first}, ":last": {"S": last}})
    items, start = [], None
    while True:
        page = aws.client("dynamodb").query(**arguments, **({"ExclusiveStartKey": start} if start else {}))
        items += page.get("Items", [])
        start = page.get("LastEvaluatedKey")
        if not start:
            return items


def _value(item: dict, aggregation: str):
    if aggregation == "avg":
        count = Decimal(item["count"]["N"])
        return Decimal(item["sum"]["N"]) / count if count else None
    if aggregation not in item:
        return None
    return Decimal(item[aggregation]["N"])


def points(table: str, stamp: str, device_id: str, metric: str, aggregation: str, start: int, end: int) -> list[dict]:
    """Points {"t": <bucket start, epoch seconds>, "value": ...} with start <= t < end, oldest first.

    `stamp` is the item attribute holding the bucket start (minute_ts or hour_ts).
    """
    found = []
    day = timeutil.day_start(start)
    while day < end:
        for item in _query(table, keys.partition(device_id, day), "00", "24"):
            if keys.metric_of(item["sk"]["S"]) != metric:
                continue
            bucket = int(item[stamp]["N"])
            value = _value(item, aggregation)
            if start <= bucket < end and value is not None:
                found.append({"t": bucket, "value": value})
        day += 86400
    return sorted(found, key=lambda point: point["t"])
