"""The deploy lock: one item per service in the `locks` table.

A deploy takes the service's lock before its first stage and gives it back when it ends, so two
deploys of one service never overlap. The item names its owner and when the lease runs out; the
table's TTL attribute is `expires_at`.
"""

from __future__ import annotations

import time
import uuid

from botocore.exceptions import ClientError

from common import aws
from pipeline import settings


class LockHeld(Exception):
    """Another deploy holds the service's lock."""


def new_owner() -> str:
    return uuid.uuid4().hex


def _table() -> str:
    return settings.load().locks_table


def read(service: str) -> dict | None:
    found = aws.client("dynamodb").get_item(TableName=_table(), Key={"service": {"S": service}}, ConsistentRead=True)
    if "Item" not in found:
        return None
    item = found["Item"]
    return {"service": service, "owner": item["owner"]["S"], "holder": item.get("holder", {}).get("S", ""),
            "acquired_at": int(item["acquired_at"]["N"]), "lease_until": int(item["lease_until"]["N"])}


def acquire(service: str, owner: str, holder: str = "") -> None:
    now = int(time.time())
    lease_until = now + int(settings.load().lock_lease_sec)
    try:
        aws.client("dynamodb").put_item(
            TableName=_table(),
            Item={"service": {"S": service}, "owner": {"S": owner}, "holder": {"S": holder},
                  "acquired_at": {"N": str(now)}, "lease_until": {"N": str(lease_until)},
                  "expires_at": {"N": str(lease_until)}},
            ConditionExpression="attribute_not_exists(service)")
    except ClientError as exc:
        if aws.error_code(exc) != "ConditionalCheckFailedException":
            raise
        current = read(service) or {}
        raise LockHeld(f"{service} is locked by {current.get('holder') or current.get('owner', 'another deploy')}") from None


def release(service: str, owner: str) -> None:
    try:
        aws.client("dynamodb").delete_item(
            TableName=_table(), Key={"service": {"S": service}},
            ConditionExpression="#o = :owner", ExpressionAttributeNames={"#o": "owner"},
            ExpressionAttributeValues={":owner": {"S": owner}})
    except ClientError as exc:
        if aws.error_code(exc) != "ConditionalCheckFailedException":
            raise
