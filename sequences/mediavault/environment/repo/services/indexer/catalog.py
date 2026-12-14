"""Reading the catalog's records for the indexer, many at a time.

`records()` is a consistent BatchGetItem on `assets` for one tenant's ids, up to READ_BATCH a call.
Two things about it are easy to get wrong:

- **Unprocessed keys.** A batch read answers at most 16 MB, and DynamoDB may also leave keys
  unprocessed when it is busy. Records of a few hundred kilobytes (assets with large metadata)
  reach the 16 MB well before a hundred keys, so unprocessed keys are normal, not an error: they
  are asked for again, with a growing pause, until none are left.
- **Missing records are an answer.** A key that comes back with no item is an asset whose record
  is gone (purged); the caller takes it out of the index. It is not retried.

The indexer only reads the catalog; it never writes it (iam/mv-indexer-role.json).
"""

from __future__ import annotations

import time

from common import aws, config, ddb

READ_BATCH = 100
ATTEMPTS = 10


class CatalogUnavailable(Exception):
    """Keys were still unprocessed after every attempt."""


def records(tenant_id: str, asset_ids: list[str]) -> dict[str, dict]:
    """The records of these assets that exist, by asset id."""
    found: dict[str, dict] = {}
    wanted = list(dict.fromkeys(asset_ids))
    for start in range(0, len(wanted), READ_BATCH):
        keys = [{"tenant_id": {"S": tenant_id}, "asset_id": {"S": asset_id}} for asset_id in wanted[start:start + READ_BATCH]]
        request = {config.ASSETS_TABLE: {"Keys": keys, "ConsistentRead": True}}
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
