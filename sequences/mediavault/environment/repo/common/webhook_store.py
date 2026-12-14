"""Tenant webhooks: the `webhooks` table.

A tenant registers *endpoints* (URLs of its own servers) in the portal; mv-webhooks announces what
happens to the tenant's assets as *events* and delivers each event to every endpoint that asked for
its type, signed with the endpoint's secret (services/webhooks, docs/adr/0019-webhooks.md).

One table, partition key `tenant_id`, sort key `entry`. Everything of a tenant sits under its own
partition; an entry's prefix says what it is:

| `entry` | What | Kept |
|---|---|---|
| `endpoint#<endpoint_id>` | an endpoint: `url`, `events`, `description`, `status` (`enabled`, `disabled`), `secret` (encrypted), failure counters | until deleted |
| `event#<event_id>` | an event: `type`, `asset_id`, `asset_version`, `payload` (JSON text), `queued_to` (endpoint ids), `fanned_out` | `EVENT_DAYS`, then the table's TTL |
| `asset#<asset_id>#<version>` | the event announced for an asset at that record version (`type`, `event_id`) | always: whether an asset was announced is decided from these |
| `delivery#<endpoint_id>#<at_ms>#<event_id>#<attempt>` | one delivery attempt and its outcome | `EVENT_DAYS`, then the TTL |

Event ids start with the time they were made (`evt_<ms in hex><random>`), so a tenant's events list
in the order they happened, and a delivery's sort key orders an endpoint's attempts by time.

**Secrets.** An endpoint's signing secret is shown to the tenant once, when it is made or rotated.
The table keeps it encrypted with the content key (`alias/mv-content`) under an encryption context
naming the tenant and the endpoint, so a copy of an item, or an item moved to another endpoint, does
not decrypt. During a rotation the previous secret is kept until `previous_until`; deliveries are
signed with both until then (docs/runbooks/webhooks.md).

This is the one module that writes the table (ADR 0003: writes to tables belong in `common/`).
"""

from __future__ import annotations

import secrets
import time

from botocore.exceptions import ClientError

from common import aws, config, ddb

TABLE = "webhooks"
EVENT_DAYS = 35
DAY = 86400
# Seconds a rotated secret keeps signing deliveries next to the new one.
ROTATION_OVERLAP_SEC = 86400

ENDPOINT, EVENT, ASSET, DELIVERY = "endpoint#", "event#", "asset#", "delivery#"
ENABLED, DISABLED = "enabled", "disabled"


class Missing(Exception):
    """The endpoint (or event) is not there, or not in the state the change expected."""


def now() -> int:
    return int(time.time())


def now_ms() -> int:
    return int(time.time() * 1000)


def new_endpoint_id() -> str:
    return "whk_" + secrets.token_hex(8)


def new_event_id(at_ms: int | None = None) -> str:
    return f"evt_{(at_ms if at_ms is not None else now_ms()):012x}{secrets.token_hex(6)}"


def new_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


def _key(tenant_id: str, entry: str) -> dict:
    return {"tenant_id": {"S": tenant_id}, "entry": {"S": entry}}


def _expires(at: int) -> int:
    return at + EVENT_DAYS * DAY


def _failed(exc: ClientError) -> bool:
    return exc.response["Error"]["Code"] in ("ConditionalCheckFailedException", "TransactionCanceledException")


def _query(tenant_id: str, prefix: str, *, limit: int | None = None, start: str | None = None,
           newest_first: bool = False) -> tuple[list[dict], str | None]:
    """Entries of a tenant under `prefix`, one page; returns (items, the `entry` to continue after)."""
    args = dict(TableName=TABLE, KeyConditionExpression="#t = :t AND begins_with(#e, :p)",
                ExpressionAttributeNames={"#t": "tenant_id", "#e": "entry"},
                ExpressionAttributeValues={":t": {"S": tenant_id}, ":p": {"S": prefix}},
                ConsistentRead=True, ScanIndexForward=not newest_first)
    if start:
        args["ExclusiveStartKey"] = _key(tenant_id, start)
    found: list[dict] = []
    while True:
        if limit:
            args["Limit"] = limit - len(found)
        page = aws.dynamodb().query(**args)
        found += [ddb.from_item(item) for item in page.get("Items", [])]
        last = page.get("LastEvaluatedKey")
        if not last:
            return found, None
        if limit and len(found) >= limit:
            return found, last["entry"]["S"]
        args["ExclusiveStartKey"] = last


# --- secrets -------------------------------------------------------------------------------------

def _context(tenant_id: str, endpoint_id: str) -> dict:
    return {"tenant_id": tenant_id, "endpoint_id": endpoint_id}


def seal(tenant_id: str, endpoint_id: str, secret: str) -> bytes:
    answer = aws.client("kms").encrypt(KeyId=config.CONTENT_KEY_ALIAS, Plaintext=secret.encode(),
                                       EncryptionContext=_context(tenant_id, endpoint_id))
    return answer["CiphertextBlob"]


def unseal(endpoint: dict, field: str = "secret") -> str:
    blob = endpoint[field]
    blob = getattr(blob, "value", blob)          # boto3 may hand back a Binary
    answer = aws.client("kms").decrypt(CiphertextBlob=bytes(blob),
                                       EncryptionContext=_context(endpoint["tenant_id"], endpoint["endpoint_id"]))
    return answer["Plaintext"].decode()


# --- endpoints -----------------------------------------------------------------------------------

def endpoints(tenant_id: str) -> list[dict]:
    """The tenant's endpoints, in the order they were made (ids are random: sorted by created_at)."""
    found, _ = _query(tenant_id, ENDPOINT)
    return sorted(found, key=lambda e: (e.get("created_at", 0), e["endpoint_id"]))


def endpoint(tenant_id: str, endpoint_id: str) -> dict | None:
    item = aws.dynamodb().get_item(TableName=TABLE, Key=_key(tenant_id, ENDPOINT + endpoint_id),
                                   ConsistentRead=True).get("Item")
    return ddb.from_item(item)


def create_endpoint(tenant_id: str, *, url: str, events: list[str], description: str) -> tuple[dict, str]:
    """A new endpoint, enabled, with a new secret. Returns (the endpoint as stored, the secret)."""
    endpoint_id, secret, at = new_endpoint_id(), new_secret(), now()
    record = {"tenant_id": tenant_id, "entry": ENDPOINT + endpoint_id, "endpoint_id": endpoint_id, "url": url,
              "events": list(events), "description": description, "status": ENABLED, "created_at": at,
              "updated_at": at, "secret": seal(tenant_id, endpoint_id, secret), "secret_set_at": at,
              "consecutive_failures": 0}
    aws.dynamodb().put_item(TableName=TABLE, Item=ddb.to_item(record),
                            ConditionExpression="attribute_not_exists(#e)", ExpressionAttributeNames={"#e": "entry"})
    return record, secret


def change_endpoint(tenant_id: str, endpoint_id: str, changes: dict, remove: tuple[str, ...] = ()) -> dict:
    """Set `changes` (and drop `remove`) on an existing endpoint. Raises Missing when it is gone."""
    changes = dict(changes, updated_at=now())
    names = {f"#n{i}": name for i, name in enumerate(changes)}
    values = {f":v{i}": ddb.value(value) for i, value in enumerate(changes.values())}
    expression = "SET " + ", ".join(f"#n{i} = :v{i}" for i in range(len(changes)))
    if remove:
        names.update({f"#r{i}": name for i, name in enumerate(remove)})
        expression += " REMOVE " + ", ".join(f"#r{i}" for i in range(len(remove)))
    names["#e"] = "entry"
    try:
        answer = aws.dynamodb().update_item(
            TableName=TABLE, Key=_key(tenant_id, ENDPOINT + endpoint_id), UpdateExpression=expression,
            ConditionExpression="attribute_exists(#e)", ExpressionAttributeNames=names,
            ExpressionAttributeValues=values, ReturnValues="ALL_NEW")
    except ClientError as exc:
        if _failed(exc):
            raise Missing(endpoint_id) from exc
        raise
    return ddb.from_item(answer.get("Attributes")) or {}


def rotate_secret(endpoint: dict) -> tuple[dict, str]:
    """A new secret for the endpoint; the one it had keeps signing for ROTATION_OVERLAP_SEC.
    Conditional on the secret being the one read, so two rotations at once leave one winner."""
    secret, at = new_secret(), now()
    sealed = seal(endpoint["tenant_id"], endpoint["endpoint_id"], secret)
    try:
        answer = aws.dynamodb().update_item(
            TableName=TABLE, Key=_key(endpoint["tenant_id"], ENDPOINT + endpoint["endpoint_id"]),
            UpdateExpression="SET #s = :new, #p = :old, #u = :until, #at = :at, #up = :at",
            ConditionExpression="#s = :old",
            ExpressionAttributeNames={"#s": "secret", "#p": "previous_secret", "#u": "previous_until",
                                      "#at": "secret_set_at", "#up": "updated_at"},
            ExpressionAttributeValues={":new": ddb.value(sealed), ":old": ddb.value(endpoint["secret"]),
                                       ":until": ddb.value(at + ROTATION_OVERLAP_SEC), ":at": ddb.value(at)},
            ReturnValues="ALL_NEW")
    except ClientError as exc:
        if _failed(exc):
            raise Missing(endpoint["endpoint_id"]) from exc
        raise
    return ddb.from_item(answer["Attributes"]), secret


def delete_endpoint(tenant_id: str, endpoint_id: str) -> bool:
    """Remove an endpoint. Its events and delivery records stay until they expire."""
    try:
        aws.dynamodb().delete_item(TableName=TABLE, Key=_key(tenant_id, ENDPOINT + endpoint_id),
                                   ConditionExpression="attribute_exists(#e)", ExpressionAttributeNames={"#e": "entry"})
    except ClientError as exc:
        if _failed(exc):
            return False
        raise
    return True


def count_failure(endpoint: dict, at: int, disable_after: int) -> bool:
    """Count one failed delivery on the endpoint; disable it when this makes `disable_after` in a
    row. Returns True when this call disabled it."""
    tenant_id, endpoint_id = endpoint["tenant_id"], endpoint["endpoint_id"]
    try:
        answer = aws.dynamodb().update_item(
            TableName=TABLE, Key=_key(tenant_id, ENDPOINT + endpoint_id),
            UpdateExpression="SET #l = :at, #s = if_not_exists(#s, :at) ADD #c :one",
            ConditionExpression="attribute_exists(#e)",
            ExpressionAttributeNames={"#l": "last_failure_at", "#s": "failing_since", "#c": "consecutive_failures",
                                      "#e": "entry"},
            ExpressionAttributeValues={":at": ddb.value(at), ":one": ddb.value(1)}, ReturnValues="ALL_NEW")
    except ClientError as exc:
        if _failed(exc):
            return False
        raise
    stored = ddb.from_item(answer["Attributes"])
    if stored.get("status") != ENABLED or stored.get("consecutive_failures", 0) < disable_after:
        return False
    try:
        aws.dynamodb().update_item(
            TableName=TABLE, Key=_key(tenant_id, ENDPOINT + endpoint_id),
            UpdateExpression="SET #st = :disabled, #r = :reason, #up = :at",
            ConditionExpression="#st = :enabled",
            ExpressionAttributeNames={"#st": "status", "#r": "disabled_reason", "#up": "updated_at"},
            ExpressionAttributeValues={":disabled": ddb.value(DISABLED), ":enabled": ddb.value(ENABLED),
                                       ":reason": ddb.value(f"{disable_after} deliveries in a row failed"),
                                       ":at": ddb.value(at)})
    except ClientError as exc:
        if _failed(exc):
            return False
        raise
    return True


def count_success(endpoint: dict, at: int) -> None:
    """A delivery succeeded: the failure count starts again. Written only when there is something to
    reset or the last success is older than a minute, so a busy endpoint costs no write per event."""
    if not endpoint.get("consecutive_failures") and at - endpoint.get("last_success_at", 0) < 60:
        return
    try:
        aws.dynamodb().update_item(
            TableName=TABLE, Key=_key(endpoint["tenant_id"], ENDPOINT + endpoint["endpoint_id"]),
            UpdateExpression="SET #c = :zero, #l = :at REMOVE #s", ConditionExpression="attribute_exists(#e)",
            ExpressionAttributeNames={"#c": "consecutive_failures", "#l": "last_success_at", "#s": "failing_since",
                                      "#e": "entry"},
            ExpressionAttributeValues={":zero": ddb.value(0), ":at": ddb.value(at)})
    except ClientError as exc:
        if not _failed(exc):
            raise


# --- events and what was announced for each asset --------------------------------------------------

def history(tenant_id: str, asset_id: str) -> list[dict]:
    """What was announced for an asset, oldest first."""
    found, _ = _query(tenant_id, f"{ASSET}{asset_id}#")
    return found


def history_entry(asset_id: str, version: int | None) -> str:
    """The sort key of the announcement at a record version; `None`: the record was removed."""
    return f"{ASSET}{asset_id}#" + ("removed" if version is None else f"{int(version):010d}")


def record_event(tenant_id: str, event: dict, asset_version: int | None) -> bool:
    """Store a new event and, for an asset's event, the announcement at that version, together.
    False when that version was announced already (the event is then not stored)."""
    at = event["created_at"]
    document = {"tenant_id": tenant_id, "entry": EVENT + event["event_id"], "event_id": event["event_id"],
                "type": event["type"], "created_at": at, "payload": event["payload"], "fanned_out": False,
                "queued_to": [], "expires_at": _expires(at)}
    items = []
    if event.get("asset_id"):
        document.update(asset_id=event["asset_id"], asset_version=asset_version)
        mark = {"tenant_id": tenant_id, "entry": history_entry(event["asset_id"], asset_version),
                "asset_id": event["asset_id"], "type": event["type"], "event_id": event["event_id"], "at": at}
        items.append({"Put": {"TableName": TABLE, "Item": ddb.to_item(mark),
                              "ConditionExpression": "attribute_not_exists(#e)",
                              "ExpressionAttributeNames": {"#e": "entry"}}})
    items.append({"Put": {"TableName": TABLE, "Item": ddb.to_item(document)}})
    try:
        aws.dynamodb().transact_write_items(TransactItems=items)
    except ClientError as exc:
        if _failed(exc):
            return False
        raise
    return True


def event(tenant_id: str, event_id: str) -> dict | None:
    item = aws.dynamodb().get_item(TableName=TABLE, Key=_key(tenant_id, EVENT + event_id), ConsistentRead=True).get("Item")
    return ddb.from_item(item)


def events(tenant_id: str, *, limit: int, after: str | None = None) -> tuple[list[dict], str | None]:
    """The tenant's events still kept, newest first, one page."""
    found, last = _query(tenant_id, EVENT, limit=limit, start=EVENT + after if after else None, newest_first=True)
    return found, (last[len(EVENT):] if last else None)


def fanned_out(tenant_id: str, event_id: str, endpoint_ids: list[str]) -> None:
    """Every delivery of the event is queued, to these endpoints."""
    aws.dynamodb().update_item(
        TableName=TABLE, Key=_key(tenant_id, EVENT + event_id), UpdateExpression="SET #f = :true, #q = :ids",
        ConditionExpression="attribute_exists(#e)",
        ExpressionAttributeNames={"#f": "fanned_out", "#q": "queued_to", "#e": "entry"},
        ExpressionAttributeValues={":true": ddb.value(True), ":ids": ddb.value(list(endpoint_ids))})


# --- delivery attempts ----------------------------------------------------------------------------

def record_attempt(tenant_id: str, attempt: dict) -> dict:
    """Keep one attempt to deliver an event to an endpoint (`endpoint_id`, `event_id`, `attempt`,
    `outcome`, and what the endpoint answered)."""
    at_ms = attempt.get("at_ms") or now_ms()
    entry = f"{DELIVERY}{attempt['endpoint_id']}#{at_ms:013d}#{attempt['event_id']}#{int(attempt['attempt']):02d}"
    record = dict(attempt, tenant_id=tenant_id, entry=entry, at_ms=at_ms, at=at_ms // 1000,
                  expires_at=_expires(at_ms // 1000))
    aws.dynamodb().put_item(TableName=TABLE, Item=ddb.to_item(record))
    return record


def attempts(tenant_id: str, endpoint_id: str, *, limit: int, after: str | None = None) -> tuple[list[dict], str | None]:
    """An endpoint's delivery attempts still kept, newest first, one page; `after` is the cursor the
    previous page returned."""
    prefix = f"{DELIVERY}{endpoint_id}#"
    found, last = _query(tenant_id, prefix, limit=limit, start=prefix + after if after else None, newest_first=True)
    return found, (last[len(prefix):] if last else None)

