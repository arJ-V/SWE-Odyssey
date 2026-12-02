"""Fault drills: controlled DynamoDB write faults for every client the factory builds.

The emulated DynamoDB never throttles and never returns unprocessed batch items, which production
does under load. So that the system can be exercised against those answers, the client factory
(common/clients.py) attaches this module to every DynamoDB client and resource it hands out. While
a drill is active (the `fault_drill` item of the `settings` table, see docs/runbooks/fault-drills.md)
the hooks below change what the caller sees, at the same layer where the real service would:

  unprocessed_rate   share of BatchWriteItem calls in which some of the requests are withheld from
                     the service and handed back in `UnprocessedItems`
  stuck_match        requests in a BatchWriteItem whose key contains this text are always withheld
                     (the key is read as "<partition key>|<sort key>"), and single-item writes
                     to such a key get the throughput error on every attempt: a part of the
                     table that stays hot
  throttle_rate      share of write attempts (PutItem, UpdateItem, DeleteItem, BatchWriteItem,
                     TransactWriteItems) answered with ProvisionedThroughputExceededException,
                     attempt by attempt, so the client's own retries see new draws
  tables             the tables the drill applies to (default: all)
  expires_at         epoch seconds after which the drill is ignored

Every injected fault is counted on the drill item (`injected_unprocessed`, `injected_throttles`;
the counts are written about once a second).
With no active drill the hooks cost one cached lookup and change nothing.
"""

from __future__ import annotations

import json
import os
import random
import time
from decimal import Decimal

import boto3
from botocore.awsrequest import AWSResponse

TABLE = os.environ.get("MF_SETTINGS_TABLE", "settings")
DRILL = "fault_drill"
REFRESH_SECONDS = 1.0
# Key attribute names of the tables in this system, partition key first.
KEY_ATTRIBUTES = ("sku", "import_id", "name", "pk", "sk", "region")
WRITE_OPERATIONS = ("PutItem", "UpdateItem", "DeleteItem", "BatchWriteItem", "TransactWriteItems")
THROTTLE_BODY = json.dumps({
    "__type": "com.amazonaws.dynamodb.v20120810#ProvisionedThroughputExceededException",
    "message": "The level of configured provisioned throughput for the table was exceeded (fault drill).",
}).encode()

_state = {"read_at": 0.0, "drill": None, "client": None}
_pending: dict[str, int] = {}
_rng = random.Random()


class _Body:
    def __init__(self, data: bytes):
        self._data = data

    def stream(self, *args, **kwargs):
        yield self._data

    def read(self, *args, **kwargs):
        data, self._data = self._data, b""
        return data


def _plain_client():
    if _state["client"] is None:
        _state["client"] = boto3.client("dynamodb", endpoint_url=os.environ.get("AWS_ENDPOINT_URL"))
    return _state["client"]


def current_drill() -> dict | None:
    """The active drill, re-read at most once per REFRESH_SECONDS."""
    now = time.time()
    if now - _state["read_at"] >= REFRESH_SECONDS:
        _state["read_at"] = now
        if _pending:
            flush()
        try:
            item = _plain_client().get_item(TableName=TABLE, Key={"name": {"S": DRILL}}).get("Item")
        except Exception:  # noqa: BLE001 - no table, no drill
            item = None
        drill = None
        if item and float(item.get("expires_at", {}).get("N", "0")) > now:
            drill = {
                "unprocessed_rate": float(item.get("unprocessed_rate", {}).get("N", "0")),
                "throttle_rate": float(item.get("throttle_rate", {}).get("N", "0")),
                "stuck_match": item.get("stuck_match", {}).get("S", ""),
                "tables": [t["S"] for t in item.get("tables", {}).get("L", [])],
            }
        _state["drill"] = drill
    return _state["drill"]


def _count(field: str, amount: int) -> None:
    """Add to the drill's injection counters. They are written to the drill item at most once
    per REFRESH_SECONDS, so that counting does not become load of its own."""
    _pending[field] = _pending.get(field, 0) + amount
    if time.time() - _state.get("flushed_at", 0.0) >= REFRESH_SECONDS:
        flush()


def flush() -> None:
    """Write the counted injections to the drill item."""
    _state["flushed_at"] = time.time()
    counted = {field: amount for field, amount in _pending.items() if amount}
    _pending.clear()
    if not counted:
        return
    try:
        names = {f"#f{i}": field for i, field in enumerate(counted)}
        values = {f":n{i}": {"N": str(amount)} for i, amount in enumerate(counted.values())}
        _plain_client().update_item(
            TableName=TABLE, Key={"name": {"S": DRILL}},
            UpdateExpression="ADD " + ", ".join(f"#f{i} :n{i}" for i in range(len(counted))),
            ConditionExpression="attribute_exists(#n)",
            ExpressionAttributeNames={**names, "#n": "name"}, ExpressionAttributeValues=values)
    except Exception:  # noqa: BLE001 - counting must never break the caller
        pass


def _applies(drill: dict, table: str) -> bool:
    return not drill["tables"] or table in drill["tables"]


def _key_text(request: dict) -> str:
    """The key of a put or delete request as "<partition key>|<sort key>" (string keys only)."""
    image = request.get("PutRequest", {}).get("Item") or request.get("DeleteRequest", {}).get("Key") or {}
    parts = []
    for name in KEY_ATTRIBUTES:
        value = image.get(name)
        if isinstance(value, dict) and "S" in value:
            parts.append(value["S"])
    return "|".join(parts)


def _withhold(model, params, context, **_):
    """before-call: take some requests out of a BatchWriteItem before it is sent."""
    drill = current_drill()
    if not drill or not (drill["unprocessed_rate"] or drill["stuck_match"]):
        return None
    body = json.loads(params["body"])
    held: dict[str, list] = {}
    kept: dict[str, list] = {}
    for table, requests in body.get("RequestItems", {}).items():
        if not _applies(drill, table):
            kept[table] = requests
            continue
        stuck = [r for r in requests if drill["stuck_match"] and drill["stuck_match"] in _key_text(r)]
        rest = [r for r in requests if r not in stuck]
        if rest and _rng.random() < drill["unprocessed_rate"]:
            cut = _rng.randint(1, len(rest))
            stuck, rest = stuck + rest[-cut:], rest[:-cut]
        if stuck:
            held[table] = stuck
        if rest:
            kept[table] = rest
    if not held:
        return None
    context["mf_fault_unprocessed"] = held
    _count("injected_unprocessed", sum(len(v) for v in held.values()))
    if kept:
        body["RequestItems"] = kept
        params["body"] = json.dumps(body).encode()
        return None
    # Nothing left to send: answer for the service.
    answer = json.dumps({"UnprocessedItems": {}}).encode()
    response = AWSResponse(params.get("url", ""), 200, {"content-type": "application/x-amz-json-1.0"}, _Body(answer))
    return response, {"UnprocessedItems": {}, "ResponseMetadata": {"HTTPStatusCode": 200, "HTTPHeaders": {}, "RetryAttempts": 0}}


def _hand_back(parsed, context, **_):
    """after-call: report the withheld requests the way the service reports unprocessed ones."""
    held = context.get("mf_fault_unprocessed")
    if held and isinstance(parsed, dict) and "Error" not in parsed:
        unprocessed = parsed.setdefault("UnprocessedItems", {})
        for table, requests in held.items():
            unprocessed.setdefault(table, []).extend(requests)


def _throttle(request, **_):
    """before-send: answer one attempt with a throughput error instead of sending it."""
    drill = current_drill()
    if not drill or not (drill["throttle_rate"] or drill["stuck_match"]):
        return None
    try:
        body = json.loads(request.body or b"{}")
    except ValueError:
        return None
    if drill["tables"]:
        named = {body.get("TableName")} | set(body.get("RequestItems", {})) | {
            (entry.get(kind) or {}).get("TableName") for entry in body.get("TransactItems", [])
            for kind in ("Put", "Update", "Delete", "ConditionCheck")}
        if not named & set(drill["tables"]):
            return None
    single = body.get("Item") or body.get("Key")
    stuck = bool(drill["stuck_match"] and single
                 and drill["stuck_match"] in _key_text({"PutRequest": {"Item": single}}))
    if not stuck and _rng.random() >= drill["throttle_rate"]:
        return None
    _count("injected_throttles", 1)
    return AWSResponse(request.url, 400, {"content-type": "application/x-amz-json-1.0",
                                          "x-amzn-requestid": "fault-drill"}, _Body(THROTTLE_BODY))


def attach(client) -> None:
    """Register the drill hooks on a DynamoDB client (or on resource.meta.client)."""
    events = client.meta.events
    events.register("before-call.dynamodb.BatchWriteItem", _withhold, unique_id="mf-fault-withhold")
    events.register_first("after-call.dynamodb.BatchWriteItem", _hand_back, unique_id="mf-fault-hand-back")
    for operation in WRITE_OPERATIONS:
        events.register(f"before-send.dynamodb.{operation}", _throttle, unique_id=f"mf-fault-throttle-{operation}")


def start(*, unprocessed_rate: float = 0.0, throttle_rate: float = 0.0, stuck_match: str = "",
          tables: list[str] | None = None, minutes: float = 10.0, client=None) -> dict:
    """Start (replace) the drill. Used by `feedctl drill start`."""
    item = {
        "name": {"S": DRILL},
        "unprocessed_rate": {"N": str(Decimal(str(unprocessed_rate)))},
        "throttle_rate": {"N": str(Decimal(str(throttle_rate)))},
        "tables": {"L": [{"S": t} for t in (tables or [])]},
        "expires_at": {"N": str(int(time.time() + minutes * 60))},
        "injected_unprocessed": {"N": "0"},
        "injected_throttles": {"N": "0"},
    }
    if stuck_match:
        item["stuck_match"] = {"S": stuck_match}
    (client or _plain_client()).put_item(TableName=TABLE, Item=item)
    return item


def stop(client=None) -> None:
    (client or _plain_client()).delete_item(TableName=TABLE, Key={"name": {"S": DRILL}})


def status(client=None) -> dict | None:
    return (client or _plain_client()).get_item(TableName=TABLE, Key={"name": {"S": DRILL}}, ConsistentRead=True).get("Item")
