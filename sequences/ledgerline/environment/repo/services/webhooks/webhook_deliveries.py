"""Webhook deliveries: the `webhook_deliveries` table, attempts and retries (docs/api-webhooks.md).

One row per webhook event and endpoint, `<endpoint id>:<event id>`, created only if it does not
exist: an event the bus delivers twice makes one delivery. States: `pending` (not tried yet),
`retrying` (due again at `next_attempt_at`), `waiting` (a pull endpoint's, until acknowledged),
`delivered`, `failed` (attempts exhausted or endpoint disabled; `webhooks redeliver`), `incomplete`
(the event lacked a field the topic sends; never sent). The body is kept until the delivery is
delivered, then only its SHA-256. Sparse index `by_state` (state, next_attempt_at) holds what is due
or waiting. Every change is a put conditioned on `record_version`, so no attempt is sent twice.
"""

from __future__ import annotations

from datetime import timedelta

from botocore.exceptions import ClientError

import webhook_endpoints
import webhook_signing
import webhook_topics
import webhook_transport
from common import aws, timeutil
from common.ledger_write import from_item, to_item

TABLE = "webhook_deliveries"
BY_STATE = "by_state"
BY_ENDPOINT = "by_endpoint"
STATES = ("pending", "retrying", "waiting", "delivered", "failed", "incomplete")
DUE_STATES = ("pending", "retrying")
KEEP_ATTEMPTS = 10


class Busy(Exception):
    """Someone else changed the delivery since it was read."""


# --- reading ----------------------------------------------------------------------------------------------

def delivery_id(endpoint_id: str, event_id: str) -> str:
    return f"{endpoint_id}:{event_id}"


def get(delivery: str) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=TABLE, Key={"delivery_id": {"S": delivery}},
                                          ConsistentRead=True).get("Item")
    return from_item(item) if item else None


def _query(**arguments) -> list[dict]:
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.query(TableName=TABLE, **arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return out


def for_endpoint(endpoint_id: str, *, since: str | None = None, state: str | None = None) -> list[dict]:
    """An endpoint's deliveries, oldest first."""
    condition, values = "endpoint_id = :e", {":e": {"S": endpoint_id}}
    if since:
        condition += " AND created_at >= :s"
        values[":s"] = {"S": since}
    rows = _query(IndexName=BY_ENDPOINT, KeyConditionExpression=condition, ExpressionAttributeValues=values)
    if state:
        rows = [row for row in rows if row.get("state") == state]
    return sorted(rows, key=lambda row: (row.get("created_at", ""), row["delivery_id"]))


def in_state(state: str, *, until: str | None = None) -> list[dict]:
    """Rows of a due or waiting state from the sparse index, earliest first (`until`: due by then)."""
    condition, values = "#s = :s", {":s": {"S": state}}
    if until:
        condition += " AND next_attempt_at <= :u"
        values[":u"] = {"S": until}
    rows = _query(IndexName=BY_STATE, KeyConditionExpression=condition, ExpressionAttributeValues=values,
                  ExpressionAttributeNames={"#s": "state"})
    return sorted(rows, key=lambda row: (row.get("next_attempt_at", ""), row["delivery_id"]))


def shown(row: dict) -> dict:
    """A delivery as tools print it: without its body."""
    out = {key: value for key, value in row.items() if key not in ("body", "attempt_log")}
    out["has_body"] = "body" in row
    out["attempt_log"] = row.get("attempt_log") or []
    return out


# --- writing ------------------------------------------------------------------------------------------------

def _expires(at: str) -> int:
    days = int(webhook_topics.delivery_policy().get("keep_days", 30))
    return int((timeutil.parse_iso(at) + timedelta(days=days)).timestamp())


def _put(row: dict, previous_version: int | None) -> None:
    if previous_version is None:
        condition = {"ConditionExpression": "attribute_not_exists(delivery_id)"}
    else:
        condition = {"ConditionExpression": "record_version = :v", "ExpressionAttributeValues": to_item({":v": previous_version})}
    try:
        aws.client("dynamodb").put_item(TableName=TABLE, Item=to_item(row), **condition)
    except ClientError as exc:
        if aws.error_code(exc) == "ConditionalCheckFailedException":
            raise Busy(row["delivery_id"]) from None
        raise


def _next(row: dict, **changes) -> dict:
    out = dict(row, **{key: value for key, value in changes.items() if value is not None})
    for key, value in changes.items():
        if value is None:
            out.pop(key, None)
    out["record_version"] = int(row.get("record_version", 0)) + 1
    return out


def create(endpoint: dict, item: dict, at: str) -> dict | None:
    """The delivery of one webhook event to one endpoint; None when it exists already (a repeat)."""
    row = {"delivery_id": delivery_id(endpoint["endpoint_id"], item["event_id"]), "endpoint_id": endpoint["endpoint_id"],
           "merchant_id": item["merchant_id"], "event_id": item["event_id"], "topic": item["topic"],
           "source": item.get("source", ""), "kind": endpoint["kind"], "created_at": at, "attempts": 0,
           "record_version": 1, "expires_at": _expires(at)}
    if "missing" in item:
        row.update(state="incomplete", missing=list(item["missing"]))
    else:
        body = webhook_topics.body_of(item["payload"])
        row.update(body=body.decode(), body_sha256=webhook_signing.body_digest(body),
                   state="waiting" if endpoint["kind"] == "pull" else "pending", next_attempt_at=at)
    try:
        _put(row, None)
    except Busy:
        return None
    return row


def _retry_at(attempts: int, at: str) -> str | None:
    waits = webhook_topics.delivery_policy().get("retry_after_minutes") or []
    if attempts > len(waits):
        return None
    return timeutil.iso_of(timeutil.parse_iso(at) + timedelta(minutes=int(waits[attempts - 1])))


def _log(row: dict, result: dict, at: str) -> list[dict]:
    entry = {"at": at, "status": result.get("status"), "error": result.get("error"), "ms": result.get("ms"),
             "answer": (result.get("answer") or "")[:120]}
    return (list(row.get("attempt_log") or []) + [{k: v for k, v in entry.items() if v not in (None, "")}])[-KEEP_ATTEMPTS:]


def attempt(row: dict, at: str, *, post=None, secrets_cache: dict | None = None) -> dict:
    """Call the endpoint for one pending or retrying delivery and record what happened."""
    post = post or webhook_transport.post
    endpoint = webhook_endpoints.get(row["endpoint_id"])
    if endpoint is None or endpoint.get("status") != "enabled":
        why = "endpoint_removed" if endpoint is None else "endpoint_disabled"
        failed = _next(row, state="failed", failed_because=why, next_attempt_at=None)
        _put(failed, int(row.get("record_version", 0)))
        return failed
    claimed = _next(row, last_claimed_at=at)        # the claim: nobody else attempts this version
    _put(claimed, int(row.get("record_version", 0)))
    cache = secrets_cache if secrets_cache is not None else {}
    if endpoint["endpoint_id"] not in cache:
        cache[endpoint["endpoint_id"]] = webhook_endpoints.signing_secrets(endpoint["endpoint_id"], at)
    policy = webhook_topics.delivery_policy()
    attempts = int(row.get("attempts", 0)) + 1
    body = row["body"].encode()
    headers = webhook_signing.headers(cache[endpoint["endpoint_id"]], timeutil.epoch_of(at), body,
                                      event_id=row["event_id"], topic=row["topic"], delivery_id=row["delivery_id"],
                                      attempt=attempts, user_agent=policy.get("user_agent", "ledgerline-webhooks/1"))
    result = post(endpoint["url"], body, headers, float(policy.get("timeout_seconds", 5)))
    if result["ok"]:
        done = _next(claimed, state="delivered", attempts=attempts, delivered_at=at, last_status=result["status"],
                     attempt_log=_log(claimed, result, at), next_attempt_at=None, body=None, failed_because=None)
    else:
        retry = _retry_at(attempts, at)
        done = _next(claimed, state="retrying" if retry else "failed", attempts=attempts, next_attempt_at=retry,
                     last_status=result.get("status"), last_error=result.get("error"),
                     attempt_log=_log(claimed, result, at),
                     failed_because=None if retry else "attempts_exhausted")
    _put(done, int(claimed["record_version"]))
    webhook_endpoints.record_attempt(endpoint["endpoint_id"], result["ok"], at)
    return done


def retry_due(now: str, *, limit: int = 200, post=None) -> dict:
    """Attempt every pending or retrying delivery that is due (the retry schedule's run)."""
    counts = {"attempted": 0, "delivered": 0, "retrying": 0, "failed": 0, "busy": 0}
    cache: dict = {}
    due = []
    for state in DUE_STATES:
        due += in_state(state, until=now)
    for row in sorted(due, key=lambda r: (r.get("next_attempt_at", ""), r["delivery_id"]))[:limit]:
        try:
            done = attempt(row, now, post=post, secrets_cache=cache)
        except (Busy, webhook_endpoints.Refused):
            counts["busy"] += 1
            continue
        counts["attempted"] += 1
        counts[done["state"]] = counts.get(done["state"], 0) + 1
    return counts


def pull(endpoint: dict, now: str, *, limit: int = 25) -> list[dict]:
    """A pull endpoint's waiting deliveries, signed now as an attempt would be: what the merchant's
    integration verifies before it acknowledges them."""
    if endpoint["kind"] != "pull":
        raise webhook_endpoints.Refused("not_a_pull_endpoint", endpoint["endpoint_id"])
    secrets = webhook_endpoints.signing_secrets(endpoint["endpoint_id"], now)
    out = []
    for row in for_endpoint(endpoint["endpoint_id"], state="waiting")[:limit]:
        body = row["body"].encode()
        out.append({"delivery_id": row["delivery_id"], "event_id": row["event_id"], "topic": row["topic"],
                    "body": row["body"], "signature": webhook_signing.header(secrets, timeutil.epoch_of(now), body)})
    return out


def ack(endpoint_id: str, deliveries: list[str], now: str) -> dict:
    """Acknowledge fetched deliveries of a pull endpoint: delivered, bodies dropped."""
    counts = {"acknowledged": 0, "unknown": 0, "not_waiting": 0}
    for delivery in deliveries:
        row = get(delivery)
        if row is None or row["endpoint_id"] != endpoint_id:
            counts["unknown"] += 1
            continue
        if row.get("state") != "waiting":
            counts["not_waiting"] += 1
            continue
        done = _next(row, state="delivered", delivered_at=now, attempts=int(row.get("attempts", 0)) + 1,
                     next_attempt_at=None, body=None)
        try:
            _put(done, int(row.get("record_version", 0)))
        except Busy:
            counts["not_waiting"] += 1
            continue
        counts["acknowledged"] += 1
    return counts


def redeliver(delivery: str, *, operator: str, now: str, post=None) -> dict:
    """Send a failed delivery again (attempts start over): at once for https, waiting for pull."""
    row = get(delivery)
    if row is None:
        raise webhook_endpoints.Refused("delivery_not_found", delivery)
    if row.get("state") != "failed":
        raise webhook_endpoints.Refused("not_failed", f"{delivery} is {row.get('state')}; only failed deliveries are sent again")
    if "body" not in row:
        raise webhook_endpoints.Refused("body_gone", f"{delivery} no longer has its body")
    endpoint = webhook_endpoints.require(row["endpoint_id"])
    if endpoint.get("status") != "enabled":
        raise webhook_endpoints.Refused("endpoint_disabled", endpoint["endpoint_id"])
    again = _next(row, state="waiting" if endpoint["kind"] == "pull" else "pending", attempts=0, next_attempt_at=now,
                  failed_because=None, redelivered_by=operator, redelivered_at=now, expires_at=_expires(now))
    _put(again, int(row.get("record_version", 0)))
    if endpoint["kind"] == "pull":
        return again
    return attempt(again, now, post=post)


def deliver_event(detail_type: str, detail: dict, now: str, *, post=None) -> dict:
    """Everything one ledger event makes: deliveries for every subscribed endpoint, first attempts."""
    counts = {"topics": 0, "deliveries": 0, "repeats": 0, "incomplete": 0, "delivered": 0, "retrying": 0, "failed": 0,
              "waiting": 0, "skipped": 0}
    cache: dict = {}
    for item in webhook_topics.payloads(detail_type, detail, now):
        if "skipped" in item:
            counts["skipped"] += 1
            continue
        counts["topics"] += 1
        for endpoint in webhook_endpoints.subscribed(item["merchant_id"], item["topic"]):
            row = create(endpoint, item, now)
            if row is None:
                counts["repeats"] += 1
                continue
            counts["deliveries"] += 1
            if row["state"] in ("incomplete", "waiting"):
                counts[row["state"]] += 1
                continue
            try:
                done = attempt(row, now, post=post, secrets_cache=cache)
            except (Busy, webhook_endpoints.Refused):
                continue                  # left pending: the retry schedule tries it again
            counts[done["state"]] = counts.get(done["state"], 0) + 1
    return counts

