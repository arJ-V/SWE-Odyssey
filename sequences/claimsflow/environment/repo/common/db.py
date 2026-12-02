"""Small DynamoDB helpers: plain Python values in, plain Python values out."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache

from common import config


@lru_cache(maxsize=1)
def _types():
    """(serializer, deserializer); boto3 is loaded on first use (see config.client)."""
    from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
    return TypeSerializer(), TypeDeserializer()


def _clean(value):
    """Floats are not accepted by DynamoDB; everything numeric is stored as a decimal."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value


def to_item(data: dict) -> dict:
    return {k: _types()[0].serialize(_clean(v)) for k, v in data.items() if v is not None}


def from_item(item: dict | None) -> dict | None:
    if item is None:
        return None
    return {k: _types()[1].deserialize(v) for k, v in item.items()}


def values(data: dict) -> dict:
    """ExpressionAttributeValues from {":name": value}."""
    return {k: _types()[0].serialize(_clean(v)) for k, v in data.items()}


def get(table: str, key: dict, *, consistent: bool = True) -> dict | None:
    out = config.client("dynamodb").get_item(TableName=table, Key=to_item(key), ConsistentRead=consistent)
    return from_item(out.get("Item"))


def query(table: str, key_name: str, key_value, *, index: str | None = None, ascending: bool = True) -> list[dict]:
    args = dict(TableName=table, KeyConditionExpression="#k = :v", ExpressionAttributeNames={"#k": key_name},
                ExpressionAttributeValues=values({":v": key_value}), ScanIndexForward=ascending)
    if index:
        args["IndexName"] = index
    else:
        args["ConsistentRead"] = True
    items, ddb = [], config.client("dynamodb")
    while True:
        page = ddb.query(**args)
        items += [from_item(i) for i in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            return items
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def scan(table: str, **args) -> list[dict]:
    items, ddb = [], config.client("dynamodb")
    args = dict(args, TableName=table)
    while True:
        page = ddb.scan(**args)
        items += [from_item(i) for i in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            return items
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def plain(value):
    """JSON-ready copy of a value read from DynamoDB (decimals become int or float)."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [plain(v) for v in value]
    return value
