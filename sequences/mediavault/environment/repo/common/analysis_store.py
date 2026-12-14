"""Media analysis results: the `analysis` table.

`mv-analyze` (services/analyze) reads an asset's original and works out its scenes and loudness. What
it found is kept here, one item per asset, so that the portal can show it again without reading the
original a second time. See docs/runbooks/analysis.md.

| Attribute | Meaning |
|---|---|
| `tenant_id`, `asset_id` | partition and sort key: the asset analysed |
| `analyzer` | the version of the analysis that produced the item (`ANALYZER` in services/analyze) |
| `analyzed_at` | epoch seconds |
| `fingerprint` | what identified the original when it was read: its SHA-256 when the record has one, otherwise its key. Never shown to clients |
| `media` | what the original's container header said: media type, duration, frame size |
| `results` | analysis name to its result (`scenes`, `loudness`) |
| `settings` | the settings the analysis ran with (scene threshold, loudness reference) |

An item describes one original. When the asset's original changes (it never does today: an asset
keeps the original it was uploaded with), the item is stale, and the function says so rather than
answering with it as if it were current.

An item says nothing about whether its asset is shown: that is read from the catalog every time
(a deleted asset's analysis is not shown, and is shown again when the asset is restored). Items of
assets whose records are gone are removed by the `prune` action, one tenant at a time.

This is the one module that writes the table (ADR 0003: writes to tables belong in `common/`).
"""

from __future__ import annotations

from decimal import Decimal

from botocore.exceptions import ClientError

from common import aws, ddb

TABLE = "analysis"
PAGE = 100


class Overtaken(Exception):
    """A newer analysis of the asset was stored while this one ran."""


def _key(tenant_id: str, asset_id: str) -> dict:
    return {"tenant_id": {"S": tenant_id}, "asset_id": {"S": asset_id}}


def get(tenant_id: str, asset_id: str) -> dict | None:
    answer = aws.dynamodb().get_item(TableName=TABLE, Key=_key(tenant_id, asset_id), ConsistentRead=True)
    return ddb.from_item(answer.get("Item"))


def _stored(value):
    """Results hold fractions (a cut's strength, a loudness); DynamoDB takes them as decimals."""
    if isinstance(value, float):
        return Decimal(repr(value))
    if isinstance(value, dict):
        return {k: _stored(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_stored(v) for v in value]
    return value


def put(item: dict) -> dict:
    """Store an analysis, unless one that finished later is stored already (two requests for the same
    asset may run at once; the later reading wins, whichever request ends first)."""
    try:
        aws.dynamodb().put_item(
            TableName=TABLE, Item=ddb.to_item(_stored(item)),
            ConditionExpression="attribute_not_exists(asset_id) OR analyzed_at < :after",
            ExpressionAttributeValues={":after": ddb.value(int(item["analyzed_at"]) + 1)})
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise Overtaken(item["asset_id"]) from exc
        raise
    return item


def forget(tenant_id: str, asset_id: str) -> bool:
    """Remove an asset's analysis. False when there was none."""
    try:
        aws.dynamodb().delete_item(TableName=TABLE, Key=_key(tenant_id, asset_id),
                                   ConditionExpression="attribute_exists(asset_id)")
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True


def page(tenant_id: str, *, after: str | None = None, limit: int = PAGE,
         attributes: tuple[str, ...] = ("asset_id", "analyzer", "analyzed_at", "fingerprint")) -> tuple[list[dict], str | None]:
    """One page of a tenant's items, by asset id, with only `attributes`; and the asset id to continue
    after (None on the last page)."""
    names = {f"#a{i}": name for i, name in enumerate(dict.fromkeys(("asset_id",) + attributes))}
    args = dict(TableName=TABLE, KeyConditionExpression="tenant_id = :t",
                ExpressionAttributeValues={":t": {"S": tenant_id}}, ExpressionAttributeNames=names,
                ProjectionExpression=", ".join(names), Limit=limit)
    if after:
        args["ExclusiveStartKey"] = _key(tenant_id, after)
    answer = aws.dynamodb().query(**args)
    items = [ddb.from_item(item) for item in answer.get("Items", [])]
    last = answer.get("LastEvaluatedKey")
    return items, (last["asset_id"]["S"] if last else None)


def iter_items(tenant_id: str, attributes: tuple[str, ...] = ("asset_id", "analyzer", "analyzed_at", "fingerprint")):
    """Every item of a tenant, page by page."""
    after = None
    while True:
        items, after = page(tenant_id, after=after, attributes=attributes)
        yield from items
        if after is None:
            return
