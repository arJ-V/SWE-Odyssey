"""Reading a tenant's library for the portal's listings.

A listing reads every record of the tenant, through a projection, and filters, counts, sorts and
pages in the function. The catalog is keyed by tenant and asset id and has no index by state, media
type or date (docs/data-model.md), so a filter on any of them reads the tenant's partition either
way; reading it once per request lets the facets count the same records the page shows.

**The projection.** A library holds records with very large `metadata` (a client may send as
much as it likes), and a listing shows none of it. The query therefore names the attributes the
listing uses: `presenter.LISTED`, what files.py reads (`files.ATTRIBUTES`), the times, and the
catalog field of every kind in service (registry.py), so that a kind added to profiles/ is listed
without a change here. An attribute that a listing should show and that is not projected is
simply absent from the answer; add it to the module that reads it, and it is projected.

**Pushed down.** The creation-time range is sent with the query (`FilterExpression`), because
"this month" is the common filter and it discards most of a large library before it leaves the
table. Everything else is decided here, on the projected records. Records the portal does not
show (visibility.py) are dropped before anything is counted.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from common import aws, config, ddb

import files
import presenter
import registry
import visibility

# Always projected: identity, state and what the filters and sorts read.
_BASE = ("tenant_id", "asset_id", "state", "media_type", "original_name", "size_bytes", "created_at",
         "updated_at", "failure_reason")


def projected() -> list[str]:
    """Every attribute a listing reads from a record."""
    wanted = set(_BASE) | set(presenter.LISTED) | set(files.ATTRIBUTES) | set(registry.catalog_fields())
    return sorted(wanted)


@dataclass(frozen=True)
class Filters:
    """What a listing is narrowed to. Empty tuples and None mean "any"."""

    states: tuple[str, ...] = ()
    media: tuple[str, ...] = ()
    created_from: int | None = None     # inclusive, epoch seconds
    created_to: int | None = None       # exclusive
    updated_from: int | None = None     # inclusive; a record never updated counts its creation
    name: str | None = None             # case-insensitive part of the original's name
    has: tuple[str, ...] = ()           # rendition kinds the asset must all have

    def described(self) -> dict:
        """The filters as plain data: for cursors (their fingerprint) and for echoing back."""
        out: dict = {}
        for name in ("states", "media", "has"):
            if getattr(self, name):
                out[name] = sorted(getattr(self, name))
        for name in ("created_from", "created_to", "updated_from", "name"):
            if getattr(self, name) is not None:
                out[name] = getattr(self, name)
        return out

    def without(self, name: str) -> "Filters":
        """These filters with one of them dropped (a facet counts with every filter but its own)."""
        return Filters(**{**self.__dict__, name: () if name in ("states", "media", "has") else None})

    def matches(self, record: dict) -> bool:
        if self.states and record.get("state") not in self.states:
            return False
        if self.media and record.get("media_type") not in self.media:
            return False
        created = record.get("created_at")
        if self.created_from is not None and (created is None or created < self.created_from):
            return False
        if self.created_to is not None and (created is None or created >= self.created_to):
            return False
        if self.updated_from is not None and (_changed(record) or 0) < self.updated_from:
            return False
        if self.name is not None and self.name.casefold() not in (record.get("original_name") or "").casefold():
            return False
        if self.has and not set(self.has) <= set(files.kinds_of(record)):
            return False
        return True


def _changed(record: dict) -> int | None:
    return record.get("updated_at") if record.get("updated_at") is not None else record.get("created_at")


def _query(tenant_id: str, filters: Filters) -> list[dict]:
    attributes = projected()
    names = {f"#a{i}": name for i, name in enumerate(attributes)}
    values = {":tenant": {"S": tenant_id}}
    pushed = []
    if filters.created_from is not None:
        values[":from"] = ddb.value(filters.created_from)
        pushed.append("#created >= :from")
    if filters.created_to is not None:
        values[":to"] = ddb.value(filters.created_to)
        pushed.append("#created < :to")
    arguments = dict(TableName=config.ASSETS_TABLE, KeyConditionExpression="#tenant = :tenant",
                     ProjectionExpression=", ".join(names), ExpressionAttributeValues=values)
    names.update({"#tenant": "tenant_id"})
    if pushed:
        names["#created"] = "created_at"
        arguments["FilterExpression"] = " AND ".join(pushed)
    arguments["ExpressionAttributeNames"] = names
    records: list[dict] = []
    while True:
        page = aws.dynamodb().query(**arguments)
        records += [ddb.from_item(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            return records
        arguments["ExclusiveStartKey"] = page["LastEvaluatedKey"]


@dataclass
class Library:
    """The tenant's records the portal shows, within the pushed-down range, before other filters."""

    tenant_id: str
    records: list[dict] = field(default_factory=list)

    def matching(self, filters: Filters) -> list[dict]:
        return [record for record in self.records if filters.matches(record)]

    def facets(self, filters: Filters) -> dict:
        """Counts of the matching records by state, media type and rendition kind. Each count
        applies every filter except its own, so a client can show what choosing another value
        would find."""
        by_state: dict[str, int] = {}
        for record in self.matching(filters.without("states")):
            by_state[record.get("state") or "uploaded"] = by_state.get(record.get("state") or "uploaded", 0) + 1
        by_media: dict[str, int] = {}
        for record in self.matching(filters.without("media")):
            media = record.get("media_type") or "unknown"
            by_media[media] = by_media.get(media, 0) + 1
        by_kind: dict[str, int] = {}
        for record in self.matching(filters.without("has")):
            for kind in files.kinds_of(record):
                by_kind[kind] = by_kind.get(kind, 0) + 1
        return {"state": dict(sorted(by_state.items())), "media_type": dict(sorted(by_media.items())),
                "renditions": dict(sorted(by_kind.items()))}


def read(tenant_id: str, filters: Filters | None = None) -> Library:
    """The records of `tenant_id` the portal shows, narrowed by what can be pushed down."""
    filters = filters or Filters()
    shown = [record for record in _query(tenant_id, filters) if visibility.shown(record)]
    return Library(tenant_id, shown)


def one(tenant_id: str, asset_id: str) -> dict | None:
    """One record, through the listing's projection (without `metadata`): for the routes that
    answer about files and state, which a client polls, so that a poll never reads a large record
    whole."""
    attributes = projected()
    names = {f"#a{i}": name for i, name in enumerate(attributes)}
    item = aws.dynamodb().get_item(
        TableName=config.ASSETS_TABLE, Key={"tenant_id": {"S": tenant_id}, "asset_id": {"S": asset_id}},
        ProjectionExpression=", ".join(names), ExpressionAttributeNames=names, ConsistentRead=True).get("Item")
    return ddb.from_item(item)


# BatchGetItem takes at most this many keys per call.
BATCH = 100
# Rounds of retrying keys the table did not process (throttling) before giving up.
BATCH_ROUNDS = 5


def many(tenant_id: str, asset_ids: list[str]) -> dict[str, dict]:
    """Several records of one tenant by id, through the listing's projection: asset id -> record,
    for the ids that exist. Keys the table leaves unprocessed are asked for again, a few rounds
    with a growing pause; a key still unprocessed after that is an error, not a missing asset."""
    attributes = projected()
    names = {f"#a{i}": name for i, name in enumerate(attributes)}
    found: dict[str, dict] = {}
    unique = list(dict.fromkeys(asset_ids))
    for start in range(0, len(unique), BATCH):
        request = {config.ASSETS_TABLE: {
            "Keys": [{"tenant_id": {"S": tenant_id}, "asset_id": {"S": asset_id}} for asset_id in unique[start:start + BATCH]],
            "ProjectionExpression": ", ".join(names), "ExpressionAttributeNames": names, "ConsistentRead": True}}
        for attempt in range(BATCH_ROUNDS):
            answer = aws.dynamodb().batch_get_item(RequestItems=request)
            for item in answer.get("Responses", {}).get(config.ASSETS_TABLE, []):
                record = ddb.from_item(item)
                found[record["asset_id"]] = record
            request = answer.get("UnprocessedKeys") or {}
            if not request:
                break
            time.sleep(min(0.05 * 2 ** attempt, 1.0))
        else:
            raise RuntimeError(f"the catalog left {len(request[config.ASSETS_TABLE]['Keys'])} keys unprocessed")
    return found
