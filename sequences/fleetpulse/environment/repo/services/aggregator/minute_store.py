"""Writes to readings_1m: one item per device, minute and metric (docs/data-model.md).

Every item carries `sum` and `count` (an average is sum / count); `min` and `max` are kept for
the metrics that ask for them. Updates are single UpdateItem calls, so two invocations working on
the same item never overwrite each other's work.
"""

from __future__ import annotations

from decimal import Decimal

from botocore.exceptions import ClientError

from common import aws, config, keys, timeutil
from metrics_table import MINUTE

_NAMES = {"#sum": "sum", "#count": "count"}


def _add(key: dict, device_id: str, metric: str, minute: int, expires: int, value: Decimal) -> None:
    aws.client("dynamodb").update_item(
        TableName=keys.MINUTE_TABLE, Key=key,
        UpdateExpression=("SET device_id = :d, metric = :m, minute_ts = :t, expires_at = :e, updated_at = :u "
                          "ADD #sum :v, #count :one"),
        ExpressionAttributeNames=_NAMES,
        ExpressionAttributeValues={
            ":d": {"S": device_id}, ":m": {"S": metric}, ":t": {"N": str(minute)}, ":e": {"N": str(expires)},
            ":u": {"N": str(timeutil.now())}, ":v": {"N": str(value)}, ":one": {"N": "1"}})


def _keep_extreme(key: dict, name: str, comparison: str, value: Decimal) -> None:
    """Set `name` to value when the item has none yet or value is beyond it (`<` for min, `>` for max)."""
    try:
        aws.client("dynamodb").update_item(
            TableName=keys.MINUTE_TABLE, Key=key, UpdateExpression="SET #a = :v",
            ConditionExpression=f"attribute_not_exists(#a) OR :v {comparison} #a",
            ExpressionAttributeNames={"#a": name}, ExpressionAttributeValues={":v": {"N": str(value)}})
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise


def apply(reading: dict, bucket_ts: float) -> int:
    """Fold one reading into the minute that contains bucket_ts. Returns the number of metrics applied."""
    device_id = reading["device_id"]
    minute = timeutil.minute_start(bucket_ts)
    expires = minute + config.setting_int("minute_retention_sec", 86400)
    applied = 0
    for metric, raw in reading.get("metrics", {}).items():
        aggregations = MINUTE.get(metric)
        if not aggregations:
            continue
        value = Decimal(str(raw))
        key = {"pk": {"S": keys.partition(device_id, minute)}, "sk": {"S": keys.minute_sort(minute, metric)}}
        _add(key, device_id, metric, minute, expires, value)
        if "min" in aggregations:
            _keep_extreme(key, "min", "<", value)
        if "max" in aggregations:
            _keep_extreme(key, "max", ">", value)
        applied += 1
    return applied
