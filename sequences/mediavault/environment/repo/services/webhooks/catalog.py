"""Reading the records of changed assets, many at a time, without what an event does not show.

A consistent BatchGetItem on `assets` for one tenant's ids, projected to what decide.py and an
event's body need: the attributes the APIs show (`views.PUBLIC`), every kind's catalog field from
the registry (an event lists the kinds whose files the record names), `updated_at` and `version`.
Client metadata is not read: it can be hundreds of kilobytes, and no event carries it.

Keys DynamoDB leaves unprocessed are asked for again with a growing pause. A key that comes back
with no item is an asset whose record is gone; that is an answer, not a failure.
"""

from __future__ import annotations

import time

from common import aws, config, ddb, profiles, views

READ_BATCH = 100
ATTEMPTS = 8


class CatalogUnavailable(Exception):
    """Keys were still unprocessed after every attempt."""


def attributes() -> list[str]:
    fields = [profile["catalog_field"] for _, profile in sorted(profiles.load_all().items())]
    return list(dict.fromkeys([*views.PUBLIC, *fields, "updated_at"]))


def projection() -> tuple[str, dict]:
    names = {f"#p{i}": name for i, name in enumerate(attributes())}
    return ", ".join(names), names


def records(tenant_id: str, asset_ids: list[str]) -> dict[str, dict]:
    """The records of these assets that exist, by asset id."""
    expression, names = projection()
    found: dict[str, dict] = {}
    wanted = list(dict.fromkeys(asset_ids))
    for start in range(0, len(wanted), READ_BATCH):
        keys = [{"tenant_id": {"S": tenant_id}, "asset_id": {"S": a}} for a in wanted[start:start + READ_BATCH]]
        request = {config.ASSETS_TABLE: {"Keys": keys, "ConsistentRead": True, "ProjectionExpression": expression,
                                         "ExpressionAttributeNames": names}}
        for attempt in range(ATTEMPTS):
            response = aws.dynamodb().batch_get_item(RequestItems=request)
            for item in response.get("Responses", {}).get(config.ASSETS_TABLE, []):
                record = ddb.from_item(item)
                found[record["asset_id"]] = record
            request = response.get("UnprocessedKeys") or {}
            if not request:
                break
            time.sleep(min(0.05 * 2 ** attempt, 2.0))
        else:
            left = len(request.get(config.ASSETS_TABLE, {}).get("Keys", []))
            raise CatalogUnavailable(f"{left} records of {tenant_id} still unprocessed after {ATTEMPTS} attempts")
    return found
