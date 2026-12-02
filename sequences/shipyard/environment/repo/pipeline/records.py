"""Release records: the `releases` table (docs/release-records.md describes every field).

One item per release attempt, keyed by service and release id. Release ids sort by time. A record
is written when a deploy starts (status in_progress) and updated as stages finish; the `record`
stage, or the failure path of the runner, gives it its final status.
"""

from __future__ import annotations

import datetime
import decimal
import secrets

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

from common import aws
from pipeline import settings

_serialize, _deserialize = TypeSerializer().serialize, TypeDeserializer().deserialize


def _table() -> str:
    return settings.load().releases_table


def utcnow() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_release_id(at: str | None = None) -> str:
    """<UTC timestamp>-<4 hex>, e.g. 20261103T141207Z-9f3c."""
    stamp = (at or utcnow()).replace("-", "").replace(":", "")
    return f"{stamp}-{secrets.token_hex(2)}"


def _plain(value):
    if isinstance(value, decimal.Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _stored(value):
    if isinstance(value, float):
        return decimal.Decimal(str(value))
    if isinstance(value, dict):
        return {key: _stored(item) for key, item in value.items() if item is not None}
    if isinstance(value, (list, tuple)):
        return [_stored(item) for item in value]
    return value


def put(record: dict, *, new: bool = False) -> None:
    item = {key: _serialize(value) for key, value in _stored(record).items()}
    args = {"ConditionExpression": "attribute_not_exists(release_id)"} if new else {}
    aws.client("dynamodb").put_item(TableName=_table(), Item=item, **args)


def get(service: str, release_id: str) -> dict | None:
    found = aws.client("dynamodb").get_item(
        TableName=_table(), Key={"service": {"S": service}, "release_id": {"S": release_id}}, ConsistentRead=True)
    return _plain({key: _deserialize(value) for key, value in found["Item"].items()}) if "Item" in found else None


def history(service: str, limit: int | None = None) -> list[dict]:
    """The service's records, newest first."""
    ddb, items, start = aws.client("dynamodb"), [], None
    while True:
        args = {"ExclusiveStartKey": start} if start else {}
        page = ddb.query(TableName=_table(), KeyConditionExpression="service = :s",
                         ExpressionAttributeValues={":s": {"S": service}}, ScanIndexForward=False,
                         ConsistentRead=True, **args)
        items += [_plain({key: _deserialize(value) for key, value in item.items()}) for item in page["Items"]]
        start = page.get("LastEvaluatedKey")
        if not start or (limit and len(items) >= limit):
            return items[:limit] if limit else items


def last_successful(service: str) -> dict | None:
    """The newest record with status succeeded: the release that is supposed to be live."""
    return next((record for record in history(service) if record.get("status") == "succeeded"), None)
