"""Partitions of the lake: object keys, the index, and the only code that writes either.

A partition is one tenant's events for one date. Its objects live in the lake bucket under
`dt=<date>/tenant=<tenant>/part-<nnnnn>.jsonl.gz`; its manifest is the set of `lake_index` items
with pk `<date>#<tenant>`, in sort-key order:

    part "00001"       one item per part, written once:
                         kind, key, sha256, prev_hash, count, min_ts, max_ts, written_at
    part "00001/m01"   one item per change made to that part afterwards (a record):
                         kind (rewrite | expired | repair), key, sha256, prev_hash, count,
                         min_ts, max_ts, reason, written_at

Items are never updated or deleted. docs/adr/0002-hash-chain.md says how the hashes link and
docs/adr/0003-rewrite-records.md what a record must contain.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from common import codec, config
from common.timeutil import now_ts

GENESIS = "0" * 64
PART = re.compile(r"^\d{5}$")
RECORD = re.compile(r"^(\d{5})/m(\d{2})$")

_serialize = TypeSerializer().serialize
_deserialize = TypeDeserializer().deserialize


class Conflict(Exception):
    """An index item with this key already exists."""


def pk(tenant: str, dt: str) -> str:
    return f"{dt}#{tenant}"


def object_key(tenant: str, dt: str, number: int) -> str:
    return f"dt={dt}/tenant={tenant}/part-{number:05d}.jsonl.gz"


def part_number(entry: dict) -> int:
    return int(entry["part"][:5])


def is_part(entry: dict) -> bool:
    return PART.match(entry["part"]) is not None


def is_record(entry: dict) -> bool:
    return RECORD.match(entry["part"]) is not None


def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, set)):
        return [_plain(item) for item in value]
    return value


def entries(tenant: str, dt: str) -> list[dict]:
    """Every index item of the partition, in sort-key order."""
    ddb = config.client("dynamodb")
    request = {"TableName": config.INDEX_TABLE, "ConsistentRead": True, "KeyConditionExpression": "pk = :pk",
               "ExpressionAttributeValues": {":pk": {"S": pk(tenant, dt)}}}
    items = []
    while True:
        page = ddb.query(**request)
        items += [{key: _plain(_deserialize(value)) for key, value in item.items()} for item in page["Items"]]
        if "LastEvaluatedKey" not in page:
            return items
        request["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _put(entry: dict, *, new: bool) -> None:
    request = {"TableName": config.INDEX_TABLE, "Item": {key: _serialize(value) for key, value in entry.items()}}
    if new:
        request["ConditionExpression"] = "attribute_not_exists(pk)"
    try:
        config.client("dynamodb").put_item(**request)
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise Conflict(f"{entry['pk']} {entry['part']}") from None
        raise


def _summary(events: list[dict]) -> dict:
    ordered = codec.order(events)
    return {"count": len(ordered), "min_ts": ordered[0]["ts"] if ordered else "",
            "max_ts": ordered[-1]["ts"] if ordered else ""}


# --- new parts (the collector's write path) ------------------------------------------------------

@dataclass(frozen=True)
class Slot:
    """Where the next part of a partition goes."""
    tenant: str
    dt: str
    number: int
    prev_hash: str


def next_slot(tenant: str, dt: str) -> Slot:
    listing = entries(tenant, dt)
    return Slot(tenant, dt, len(listing) + 1, listing[-1]["sha256"] if listing else GENESIS)


def write(slot: Slot, events: list[dict], *, extra: dict | None = None) -> dict:
    """Write the events as the part at `slot` and register it in the index."""
    body = codec.encode(events)
    key = object_key(slot.tenant, slot.dt, slot.number)
    entry = {"pk": pk(slot.tenant, slot.dt), "part": f"{slot.number:05d}", "kind": "data", "key": key,
             "sha256": codec.sha256(body), "prev_hash": slot.prev_hash, "bytes": len(body),
             "written_at": now_ts(), **_summary(events), **(extra or {})}
    config.client("s3").put_object(Bucket=config.LAKE_BUCKET, Key=key, Body=body)
    _put(entry, new=False)
    return entry


def quarantine(name: str, events: list[dict]) -> str:
    """Keep events the collector refused, outside every partition, for someone to look at."""
    key = f"quarantine/{name}.jsonl"
    config.client("s3").put_object(Bucket=config.LAKE_BUCKET, Key=key,
                                   Body=b"".join(codec.line(event) for event in events))
    return key


# --- changes to existing parts ---------------------------------------------------------------------

def read_part(entry: dict) -> list[dict]:
    """The events currently stored for a part."""
    body = config.client("s3").get_object(Bucket=config.LAKE_BUCKET, Key=entry["key"])["Body"].read()
    return codec.decode(body)


def _replaced(listing: list[dict], number: int) -> dict:
    """The entry a new record for part `number` replaces: the part itself, or the newest record
    written for it."""
    current = None
    for entry in listing:
        if entry["kind"] == "data" and part_number(entry) > number:
            break
        current = entry
    return current


def mutate(tenant: str, dt: str, number: int, change, *, reason: str, extra: dict | None = None) -> dict | None:
    """Replace the content of one part and leave a record of it.

    `change(events)` gets the part's current events and returns the events to keep. The object is
    replaced, and a `rewrite` record is added to the index that carries the hash of the new object
    and, as prev_hash, the hash of what it replaces. Returns the record, or None when `change`
    kept everything. This is the only way the content of an existing part may change
    (docs/adr/0003-rewrite-records.md).
    """
    listing = entries(tenant, dt)
    part = next((entry for entry in listing if entry["part"] == f"{number:05d}"), None)
    if part is None:
        raise KeyError(f"no part {number:05d} in {pk(tenant, dt)}")
    replaced = _replaced(listing, number)
    current = read_part(part)
    kept = codec.order(change(list(current)))
    if [event["id"] for event in kept] == [event["id"] for event in codec.order(current)]:
        return None
    body = codec.encode(kept)
    record = {"pk": part["pk"], "kind": "rewrite", "key": part["key"], "sha256": codec.sha256(body),
              "prev_hash": replaced["sha256"], "bytes": len(body), "reason": reason, "written_at": now_ts(),
              "removed": len(current) - len(kept), **_summary(kept), **(extra or {})}
    config.client("s3").put_object(Bucket=config.LAKE_BUCKET, Key=part["key"], Body=body)
    sequence = 1 + sum(1 for entry in listing if is_record(entry) and part_number(entry) == number)
    while True:
        record["part"] = f"{number:05d}/m{sequence:02d}"
        try:
            _put(record, new=True)
            return record
        except Conflict:
            sequence += 1


# --- markers ---------------------------------------------------------------------------------------

def put_marker(name: str, document: bytes) -> str:
    """Store a small document under `_meta/` in the lake bucket (the seed manifest, for instance)."""
    key = f"_meta/{name}"
    config.client("s3").put_object(Bucket=config.LAKE_BUCKET, Key=key, Body=document)
    return key


def get_marker(name: str) -> bytes | None:
    try:
        return config.client("s3").get_object(Bucket=config.LAKE_BUCKET, Key=f"_meta/{name}")["Body"].read()
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise
