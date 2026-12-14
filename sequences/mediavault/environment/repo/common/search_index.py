"""The search index (table `search_index`): what the indexer keeps and the search route reads.

The index is derived data. It is built from the catalog by the indexer (services/indexer), which
follows the stream of changes to `assets`, and it can be rebuilt from the catalog at any time; it
holds nothing that is not in a record. See docs/adr/0016-search.md.

One partition per tenant (`tenant_id`), one item per asset, its *document*, under the sort key
`entry` = `doc#<asset_id>`. A document holds what a search result shows and the terms the asset is
found by (`terms`, term to weight, at most services/indexer/terms.MAX_TERMS of them). It copies
nothing that can be large (the client's metadata gives terms and is not copied), so a document is
a few kilobytes however large its record is, and a tenant's documents are read in a page or a few.

**Why documents and no postings.** An inverted index (an item per term and asset) answers a word
without reading the tenant's documents, and costs an item write per term of every asset that
changes: a release step that touches every record of the library would write tens of thousands
of items in the same minutes, into the same database as the step. Search reads a tenant's
documents instead, `DOC_PAGE` at a time and at most `MAX_DOCUMENTS`, which libraries of today's
size are well within. The `entry` prefix leaves room for other kinds of item if that changes.

Nothing in this table is keyed by anything a client typed.
"""

from __future__ import annotations

import time
from typing import Iterable, Iterator

from common import aws, ddb

TABLE = "search_index"
DOC = "doc#"

# DynamoDB's limits on one BatchWriteItem and one BatchGetItem call.
WRITE_BATCH = 25
READ_BATCH = 100
# How often an unprocessed batch is sent again before the call gives up.
BATCH_ATTEMPTS = 8
# Documents a search reads at most, and per query page.
MAX_DOCUMENTS = 20000
DOC_PAGE = 1000


class SearchIndexError(Exception):
    """The index could not be read or written as asked."""


def doc_entry(asset_id: str) -> str:
    return f"{DOC}{asset_id}"


def _key(tenant_id: str, entry: str) -> dict:
    return {"tenant_id": {"S": tenant_id}, "entry": {"S": entry}}


# --- reads -------------------------------------------------------------------------------------

def document(tenant_id: str, asset_id: str) -> dict | None:
    """The asset's document, or None when the asset is not indexed."""
    response = aws.dynamodb().get_item(TableName=TABLE, Key=_key(tenant_id, doc_entry(asset_id)), ConsistentRead=True)
    return ddb.from_item(response.get("Item"))


def documents(tenant_id: str, asset_ids: Iterable[str]) -> dict[str, dict]:
    """The documents of these assets that exist, by asset id. Keys the service leaves unprocessed
    are asked for again, with a growing pause, as DynamoDB's guidance says."""
    wanted = list(dict.fromkeys(asset_ids))
    found: dict[str, dict] = {}
    for start in range(0, len(wanted), READ_BATCH):
        keys = [_key(tenant_id, doc_entry(asset_id)) for asset_id in wanted[start:start + READ_BATCH]]
        request = {TABLE: {"Keys": keys, "ConsistentRead": True}}
        for attempt in range(BATCH_ATTEMPTS):
            response = aws.dynamodb().batch_get_item(RequestItems=request)
            for item in response.get("Responses", {}).get(TABLE, []):
                record = ddb.from_item(item)
                found[record["asset_id"]] = record
            request = response.get("UnprocessedKeys") or {}
            if not request:
                break
            time.sleep(min(0.05 * 2 ** attempt, 1.0))
        else:
            raise SearchIndexError(f"documents of {tenant_id}: keys still unprocessed after {BATCH_ATTEMPTS} attempts")
    return found


def page(tenant_id: str, *, start_after: str | None = None, limit: int = DOC_PAGE,
         attributes: tuple[str, ...] = ()) -> tuple[list[dict], str | None]:
    """A page of a tenant's documents in asset id order: (documents, the last entry when there may
    be more, else None)."""
    names = {"#t": "tenant_id", "#e": "entry"}
    args: dict = dict(TableName=TABLE, KeyConditionExpression="#t = :t AND begins_with(#e, :e)",
                      ExpressionAttributeNames=names,
                      ExpressionAttributeValues={":t": {"S": tenant_id}, ":e": {"S": DOC}})
    if attributes:
        names.update({f"#a{i}": name for i, name in enumerate(attributes)})
        args["ProjectionExpression"] = ", ".join(["#e"] + [f"#a{i}" for i in range(len(attributes))])
    if start_after:
        args["ExclusiveStartKey"] = _key(tenant_id, start_after)
    items: list[dict] = []
    while len(items) < limit:
        answer = aws.dynamodb().query(Limit=limit - len(items), **args)
        items += [ddb.from_item(item) for item in answer.get("Items", [])]
        if "LastEvaluatedKey" not in answer:
            return items, None
        args["ExclusiveStartKey"] = answer["LastEvaluatedKey"]
    return items, items[-1]["entry"] if items else None


def iter_documents(tenant_id: str, *, attributes: tuple[str, ...] = (), most: int | None = None) -> Iterator[dict]:
    """A tenant's documents in asset id order, at most `most` (every one when None)."""
    start, seen = None, 0
    while True:
        limit = DOC_PAGE if most is None else min(DOC_PAGE, most - seen)
        if limit <= 0:
            return
        found, start = page(tenant_id, start_after=start, limit=limit, attributes=attributes)
        seen += len(found)
        yield from found
        if start is None:
            return


def count(tenant_id: str) -> int:
    """How many documents a tenant has."""
    args: dict = dict(TableName=TABLE, KeyConditionExpression="#t = :t AND begins_with(#e, :e)",
                      ExpressionAttributeNames={"#t": "tenant_id", "#e": "entry"},
                      ExpressionAttributeValues={":t": {"S": tenant_id}, ":e": {"S": DOC}}, Select="COUNT")
    total = 0
    while True:
        answer = aws.dynamodb().query(**args)
        total += int(answer.get("Count", 0))
        if "LastEvaluatedKey" not in answer:
            return total
        args["ExclusiveStartKey"] = answer["LastEvaluatedKey"]


# --- writes ------------------------------------------------------------------------------------

def _write(requests: list[dict]) -> int:
    """Send PutRequest/DeleteRequest entries in batches, again for whatever comes back
    unprocessed. Returns how many were sent."""
    for start in range(0, len(requests), WRITE_BATCH):
        pending = {TABLE: requests[start:start + WRITE_BATCH]}
        for attempt in range(BATCH_ATTEMPTS):
            response = aws.dynamodb().batch_write_item(RequestItems=pending)
            pending = response.get("UnprocessedItems") or {}
            if not pending:
                break
            time.sleep(min(0.05 * 2 ** attempt, 1.0))
        else:
            raise SearchIndexError(f"{len(pending.get(TABLE, []))} index writes still unprocessed after {BATCH_ATTEMPTS} attempts")
    return len(requests)


def write(tenant_id: str, changes: list[dict]) -> dict:
    """Make the index say, for each asset in `changes`, what the change says, in batched writes.
    A change is {"asset_id", "doc": the new document (with its "terms")}, or {"asset_id", "doc":
    None} to take the asset out. Returns {"written", "deleted"}."""
    puts, deletes = [], []
    for change in changes:
        asset_id = change["asset_id"]
        if change.get("doc") is None:
            deletes.append({"DeleteRequest": {"Key": _key(tenant_id, doc_entry(asset_id))}})
        else:
            item = dict(change["doc"], tenant_id=tenant_id, entry=doc_entry(asset_id), asset_id=asset_id)
            puts.append({"PutRequest": {"Item": ddb.to_item(item)}})
    _write(puts + deletes)
    return {"written": len(puts), "deleted": len(deletes)}
