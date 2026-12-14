"""The edge cache's store (table `edge_cache`): answers of the delivery API kept for a while, and
the fences that purges leave. See docs/adr/0017-edge-cache.md.

The edge (services/edge, function `mv-edge`, API `EdgeAPI`) answers link requests in front of the
delivery API. What it keeps is the delivery API's answer for one file of one asset of one tenant,
for a short time: never longer than the links in it stay valid, and never once the asset has
changed. Items, by partition `scope` and sort key `entry`:

| scope | entry | What |
|---|---|---|
| `<tenant>` | `<asset>#<kind>` | an entry: the answer (`status`, `body`), `stored_ms`, `fresh_until_ms`, `kind` |
| `<tenant>` | `<asset>#~fill` | the asset's fill marker: `started_ms`, the last miss that went to the delivery API |
| `<tenant>` | `<asset>#~fence` | the asset's fence: `purged_ms`, the last purge of the asset |
| `<tenant>` | `~fence` | the tenant's fence |
| `*` | `~fence#<kind>` | a kind's fence, for every tenant |
| `*` | `~fence` | the fence of a purge of everything |

**A purge is a fence and a sweep.** It first records when it happened at its scope, then deletes the
entries under it. An entry is only stored (`fill()`) if no fence over it is newer than the moment the
edge *started* asking the delivery API for it: an answer that was on its way while a purge ran is
answered to its client and not kept. Without the fence, a request that read the old record just
before a change could store its answer just after the change's purge, and the edge would serve the
old file until the entry expired. Fences outlive the longest a fill can take (FENCE_TTL_SEC) and
then expire.

**A purge on change fences only what can be affected.** The stream purges every asset whose record
changed, and most of them the edge has never been asked for. Before it asks the delivery API, a
miss leaves the asset's fill marker (`mark_fill()`); `purge_assets()` reads the tenant's items once
and fences and sweeps only the changed assets that have an entry or a fill marker. An asset with
neither has nothing kept and no fill on its way that started before the change: a fill that marks
it after that read asks the delivery API after the change, and its answer is current. A release
step that changes every record of the library thus costs the edge a read per tenant and batch,
and no writes. Purges by hand fence unconditionally.

Entries carry `kind` and fences do not, so the index `by-kind` (key `kind`, sort `entry`) holds
entries only. `expires_at` (epoch seconds) is the table's TTL attribute; reads do not rely on it,
because DynamoDB removes expired items late.
"""

from __future__ import annotations

import json
import time

from botocore.exceptions import ClientError

from common import aws, ddb

TABLE = "edge_cache"
BY_KIND = "by-kind"
EVERYWHERE = "*"
FENCE = "~fence"
FILL = "~fill"
SEPARATOR = "#"
# How long a fence is kept: longer than any fill can take (the edge function's timeout).
FENCE_TTL_SEC = 300
# Expired entries stay readable this long before DynamoDB's TTL may remove them (diagnosis).
EXPIRY_GRACE_SEC = 600
WRITE_BATCH = 25


def now_ms() -> int:
    return int(time.time() * 1000)


def entry_of(asset_id: str, kind: str) -> str:
    if SEPARATOR in asset_id or SEPARATOR in kind:
        raise ValueError("asset ids and kinds do not contain '#'")
    return f"{asset_id}{SEPARATOR}{kind}"


def asset_fence(asset_id: str) -> str:
    return f"{asset_id}{SEPARATOR}{FENCE}"


def fill_marker(asset_id: str) -> str:
    return f"{asset_id}{SEPARATOR}{FILL}"


def kind_fence(kind: str) -> str:
    return f"{FENCE}{SEPARATOR}{kind}"


def _key(scope: str, entry: str) -> dict:
    return {"scope": {"S": scope}, "entry": {"S": entry}}


# --- entries -----------------------------------------------------------------------------------

def get(tenant_id: str, asset_id: str, kind: str) -> dict | None:
    """The stored entry, fresh or not (the caller decides), or None."""
    response = aws.dynamodb().get_item(TableName=TABLE, Key=_key(tenant_id, entry_of(asset_id, kind)),
                                       ConsistentRead=True)
    item = ddb.from_item(response.get("Item"))
    if item is not None and "body" in item:
        item["answer"] = json.loads(item["body"])
    return item


def _fences(tenant_id: str, asset_id: str, kind: str) -> list[tuple[str, str]]:
    return [(EVERYWHERE, FENCE), (EVERYWHERE, kind_fence(kind)), (tenant_id, FENCE), (tenant_id, asset_fence(asset_id))]


def fill(tenant_id: str, asset_id: str, kind: str, *, status: int, answer: dict, started_ms: int,
         fresh_ms: int, origin_ms: int = 0) -> bool:
    """Store an answer, unless a purge over it happened after `started_ms`. Returns whether it was
    stored. `fresh_ms` is how long it may be served from now."""
    stored = now_ms()
    item = {"scope": tenant_id, "entry": entry_of(asset_id, kind), "tenant_id": tenant_id, "asset_id": asset_id,
            "kind": kind, "status": int(status), "body": json.dumps(answer, separators=(",", ":"), sort_keys=True),
            "stored_ms": stored, "fresh_until_ms": stored + int(fresh_ms), "origin_ms": int(origin_ms),
            "expires_at": (stored + int(fresh_ms)) // 1000 + EXPIRY_GRACE_SEC}
    checks = [{"ConditionCheck": {
        "TableName": TABLE, "Key": _key(scope, entry),
        "ConditionExpression": "attribute_not_exists(#p) OR #p < :started",
        "ExpressionAttributeNames": {"#p": "purged_ms"},
        "ExpressionAttributeValues": {":started": {"N": str(int(started_ms))}}}}
        for scope, entry in _fences(tenant_id, asset_id, kind)]
    try:
        aws.dynamodb().transact_write_items(TransactItems=checks + [{"Put": {"TableName": TABLE, "Item": ddb.to_item(item)}}])
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "TransactionCanceledException":
            reasons = [r.get("Code") for r in exc.response.get("CancellationReasons") or []]
            if "ConditionalCheckFailed" in reasons or not reasons:
                return False
        raise
    return True


def mark_fill(tenant_id: str, asset_id: str, started_ms: int) -> None:
    """Record that a fill of the asset is on its way (before the delivery API is asked)."""
    aws.dynamodb().put_item(TableName=TABLE, Item=ddb.to_item({
        "scope": tenant_id, "entry": fill_marker(asset_id), "started_ms": int(started_ms),
        "expires_at": int(started_ms) // 1000 + FENCE_TTL_SEC}))


def _query(args: dict) -> list[dict]:
    items: list[dict] = []
    while True:
        page = aws.dynamodb().query(**args)
        items += [ddb.from_item(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            return items
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def items_of(tenant_id: str, asset_id: str | None = None) -> list[dict]:
    """Every item of a tenant (an asset's, when given): entries, fill markers and fences."""
    args: dict = dict(TableName=TABLE, ExpressionAttributeNames={"#s": "scope"}, ConsistentRead=True,
                      ExpressionAttributeValues={":s": {"S": tenant_id}}, KeyConditionExpression="#s = :s")
    if asset_id is not None:
        args["KeyConditionExpression"] += " AND begins_with(#e, :e)"
        args["ExpressionAttributeNames"]["#e"] = "entry"
        args["ExpressionAttributeValues"][":e"] = {"S": f"{asset_id}{SEPARATOR}"}
    return _query(args)


def entries_of(tenant_id: str, asset_id: str | None = None) -> list[dict]:
    """A tenant's entries (an asset's, when given), markers and fences left out."""
    return [item for item in items_of(tenant_id, asset_id) if "kind" in item]


def entries_of_kind(kind: str) -> list[dict]:
    """Every tenant's entries of one kind (the index `by-kind`)."""
    return _query(dict(TableName=TABLE, IndexName=BY_KIND, KeyConditionExpression="#k = :k",
                       ExpressionAttributeNames={"#k": "kind"}, ExpressionAttributeValues={":k": {"S": kind}}))


def fences_of(tenant_id: str, asset_id: str) -> dict[str, int]:
    """The fences an entry of the asset falls under that a purge has set, by name."""
    names = {"everything": (EVERYWHERE, FENCE), "tenant": (tenant_id, FENCE), "asset": (tenant_id, asset_fence(asset_id))}
    found = {}
    for name, (scope, entry) in names.items():
        item = ddb.from_item(aws.dynamodb().get_item(TableName=TABLE, Key=_key(scope, entry), ConsistentRead=True).get("Item"))
        if item and item.get("purged_ms"):
            found[name] = int(item["purged_ms"])
    return found


# --- purges ------------------------------------------------------------------------------------

def _fence(scope: str, entry: str, reason: str) -> int:
    purged = now_ms()
    aws.dynamodb().put_item(TableName=TABLE, Item=ddb.to_item({
        "scope": scope, "entry": entry, "purged_ms": purged, "reason": reason[:200],
        "expires_at": purged // 1000 + FENCE_TTL_SEC}))
    return purged


def _batch(requests: list[dict]) -> int:
    """Send PutRequest/DeleteRequest entries 25 at a time, again for what comes back unprocessed."""
    for start in range(0, len(requests), WRITE_BATCH):
        pending = {TABLE: requests[start:start + WRITE_BATCH]}
        for attempt in range(8):
            pending = aws.dynamodb().batch_write_item(RequestItems=pending).get("UnprocessedItems") or {}
            if not pending:
                break
            time.sleep(min(0.05 * 2 ** attempt, 1.0))
        else:
            raise RuntimeError(f"{TABLE}: writes still unprocessed after 8 attempts")
    return len(requests)


def _delete(items: list[dict]) -> int:
    return _batch([{"DeleteRequest": {"Key": _key(item["scope"], item["entry"])}} for item in items])


def purge_assets(tenant_id: str, asset_ids: list[str], reason: str) -> dict:
    """Purge many changed assets of one tenant (the stream's purges): one read of the tenant's
    items, then fences for the assets that have an entry or a fill marker, in one round of batched
    writes, then their entries' deletes. Returns {"fenced": assets, "deleted": entries}."""
    changed = set(asset_ids)
    held: dict[str, list[dict]] = {}
    for item in items_of(tenant_id):
        asset_id, _, rest = item["entry"].partition(SEPARATOR)
        if asset_id in changed and (rest == FILL or "kind" in item):
            held.setdefault(asset_id, []).append(item)
    if not held:
        return {"fenced": 0, "deleted": 0}
    purged = now_ms()
    _batch([{"PutRequest": {"Item": ddb.to_item({
        "scope": tenant_id, "entry": asset_fence(asset_id), "purged_ms": purged, "reason": reason[:200],
        "expires_at": purged // 1000 + FENCE_TTL_SEC})}} for asset_id in sorted(held)])
    doomed = [item for found in held.values() for item in found if "kind" in item]
    return {"fenced": len(held), "deleted": _delete(doomed)}


def purge_asset(tenant_id: str, asset_id: str, reason: str) -> int:
    """Fence the asset, then delete its entries. Returns how many were deleted."""
    _fence(tenant_id, asset_fence(asset_id), reason)
    return _delete(entries_of(tenant_id, asset_id))


def purge_tenant(tenant_id: str, reason: str) -> int:
    _fence(tenant_id, FENCE, reason)
    return _delete(entries_of(tenant_id))


def purge_kind(kind: str, reason: str) -> int:
    _fence(EVERYWHERE, kind_fence(kind), reason)
    return _delete(entries_of_kind(kind))


def purge_everything(reason: str) -> int:
    """Fence everything, then delete every entry (a scan: for a broken edge, not routine use)."""
    _fence(EVERYWHERE, FENCE, reason)
    items, args = [], {"TableName": TABLE}
    while True:
        page = aws.dynamodb().scan(**args)
        items += [ddb.from_item(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            break
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return _delete([item for item in items if "kind" in item])
