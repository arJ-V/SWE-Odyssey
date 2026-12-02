"""The asset catalog: the `assets` table and the states an asset moves through.

An asset is one item, keyed by tenant and asset id. Its `state` only ever changes through
transition(), which checks that the move is allowed, writes with a condition on the `version`
the caller read, and increments `version`. A transition that loses a race raises Conflict and
changes nothing. See docs/adr/0003-asset-states.md.
"""

from __future__ import annotations

import time

from botocore.exceptions import ClientError

from common import aws, config, ddb

STATES = ("uploaded", "probed", "rendering", "ready", "partial", "failed", "deleted")

# from state -> states it may move to
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "uploaded": ("probed", "failed"),
    "probed": ("rendering", "failed"),
    "rendering": ("ready", "partial", "failed"),
    "ready": ("rendering", "deleted"),
    "partial": ("rendering", "deleted"),
    "failed": ("rendering", "deleted"),
    "deleted": (),
}

# Attributes left out of listings: they can be large.
_BULKY = ("metadata",)


class Conflict(Exception):
    """The asset changed since it was read (or already exists)."""


class IllegalTransition(Exception):
    """The requested move is not in TRANSITIONS."""


def now() -> int:
    return int(time.time())


def _key(tenant_id: str, asset_id: str) -> dict:
    return {"tenant_id": {"S": tenant_id}, "asset_id": {"S": asset_id}}


def get(tenant_id: str, asset_id: str) -> dict | None:
    response = aws.dynamodb().get_item(TableName=config.ASSETS_TABLE, Key=_key(tenant_id, asset_id),
                                       ConsistentRead=True)
    return ddb.from_item(response.get("Item"))


def find(asset_id: str) -> dict | None:
    """Look an asset up by id alone (operator tools; the APIs always know the tenant)."""
    response = aws.dynamodb().query(
        TableName=config.ASSETS_TABLE, IndexName=config.ASSETS_BY_ID_INDEX,
        KeyConditionExpression="asset_id = :a", ExpressionAttributeValues={":a": {"S": asset_id}})
    items = response.get("Items", [])
    if not items:
        return None
    return get(items[0]["tenant_id"]["S"], asset_id)


def list_for_tenant(tenant_id: str) -> list[dict]:
    """Every asset of a tenant, without the bulky attributes, oldest first."""
    names = {"#t": "tenant_id"}
    args = dict(TableName=config.ASSETS_TABLE, KeyConditionExpression="#t = :t",
                ExpressionAttributeValues={":t": {"S": tenant_id}})
    records: list[dict] = []
    while True:
        page = aws.dynamodb().query(ExpressionAttributeNames=names, **args)
        records += [ddb.from_item(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            break
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    for record in records:
        for name in _BULKY:
            record.pop(name, None)
    return sorted(records, key=lambda r: (r.get("created_at", 0), r["asset_id"]))


def create(record: dict) -> dict:
    """Add a new asset in its first state. Raises Conflict when the id is taken."""
    record = dict(record, version=1)
    record.setdefault("state", "uploaded")
    record.setdefault("created_at", now())
    try:
        aws.dynamodb().put_item(TableName=config.ASSETS_TABLE, Item=ddb.to_item(record),
                                ConditionExpression="attribute_not_exists(asset_id)")
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise Conflict(record["asset_id"]) from exc
        raise
    return record


def put_record(record: dict) -> dict:
    """Write a whole record as given (imports and backfills)."""
    aws.dynamodb().put_item(TableName=config.ASSETS_TABLE, Item=ddb.to_item(record))
    return record


def transition(asset: dict, to_state: str, changes: dict | None = None, remove: tuple[str, ...] = ()) -> dict:
    """Move `asset` (as read) to `to_state`, setting `changes` and dropping `remove` with it.

    Returns the record as written. Raises IllegalTransition for a move TRANSITIONS does not
    list and Conflict when the stored version is no longer the one in `asset`.
    """
    from_state = asset["state"]
    if to_state not in TRANSITIONS.get(from_state, ()):
        raise IllegalTransition(f"{asset['asset_id']}: {from_state} -> {to_state}")
    changes = dict(changes or {})
    changes.update(state=to_state, version=asset["version"] + 1, updated_at=now())
    names = {f"#n{i}": name for i, name in enumerate(changes)}
    values = {f":v{i}": ddb.value(value) for i, value in enumerate(changes.values())}
    expression = "SET " + ", ".join(f"#n{i} = :v{i}" for i in range(len(changes)))
    if remove:
        names.update({f"#r{i}": name for i, name in enumerate(remove)})
        expression += " REMOVE " + ", ".join(f"#r{i}" for i in range(len(remove)))
    names.update({"#version": "version", "#state": "state"})
    values.update({":expected": ddb.value(asset["version"]), ":from": ddb.value(from_state)})
    try:
        aws.dynamodb().update_item(
            TableName=config.ASSETS_TABLE, Key=_key(asset["tenant_id"], asset["asset_id"]),
            UpdateExpression=expression, ConditionExpression="#version = :expected AND #state = :from",
            ExpressionAttributeNames=names, ExpressionAttributeValues=values)
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise Conflict(asset["asset_id"]) from exc
        raise
    updated = {k: v for k, v in asset.items() if k not in remove}
    updated.update(changes)
    return updated


def set_rendition(tenant_id: str, asset_id: str, kind: str, field: str, key: str, size: int) -> None:
    """Record where a rendition was written and how large it is. Not a state change: renders of
    different kinds run side by side and each writes only its own attributes."""
    aws.dynamodb().update_item(
        TableName=config.ASSETS_TABLE, Key=_key(tenant_id, asset_id),
        UpdateExpression="SET #field = :key, #sizes.#kind = :size",
        ConditionExpression="attribute_exists(asset_id)",
        ExpressionAttributeNames={"#field": field, "#sizes": "rendition_sizes", "#kind": kind},
        ExpressionAttributeValues={":key": {"S": key}, ":size": {"N": str(size)}})
