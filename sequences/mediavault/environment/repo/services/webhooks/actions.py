"""Operator actions of mv-webhooks, invoked directly with `{"action": ...}`; the payloads are listed in
docs/runbooks/webhooks.md.

Every action that names events works on one tenant; none lists events or endpoints across tenants.
A replayed delivery carries the event's id and body unchanged: receivers that keep ids see a repeat.
"""

from __future__ import annotations

import endpoints as endpoint_views
import events
import queueing
from common import aws, webhook_store

REDRIVE_DEFAULT = 100
REDRIVE_MAX = 1000


class OperatorError(ValueError):
    pass


def _tenant(event: dict) -> str:
    tenant_id = event.get("tenant_id")
    if not isinstance(tenant_id, str) or not tenant_id:
        raise OperatorError("tenant_id is required")
    return tenant_id


def stats(event: dict) -> dict:
    return {"ok": True, "deliveries": queueing.depth(queueing.QUEUE),
            "dead_letters": queueing.depth(queueing.DEAD_LETTERS)}


def list_endpoints(event: dict) -> dict:
    tenant_id = _tenant(event)
    at = webhook_store.now()
    return {"ok": True, "tenant_id": tenant_id,
            "endpoints": [endpoint_views.view(e, at) for e in webhook_store.endpoints(tenant_id)]}


def replay(event: dict) -> dict:
    tenant_id = _tenant(event)
    event_id = event.get("event_id")
    stored = webhook_store.event(tenant_id, event_id) if isinstance(event_id, str) and event_id else None
    if stored is None:
        raise OperatorError(f"{tenant_id} has no event {event_id!r} (events are kept {webhook_store.EVENT_DAYS} days)")
    wanted = event.get("endpoint_id")
    targets = []
    for found in webhook_store.endpoints(tenant_id):
        if wanted and found["endpoint_id"] != wanted:
            continue
        if found.get("status") == webhook_store.ENABLED and events.wanted_by(found, stored["type"]):
            targets.append(found["endpoint_id"])
    if wanted and not targets:
        raise OperatorError(f"endpoint {wanted} is not an enabled endpoint of {tenant_id} for {stored['type']}")
    queued = queueing.send(tenant_id, event_id, targets) if targets else 0
    return {"ok": True, "tenant_id": tenant_id, "event_id": event_id, "queued": queued, "endpoints": targets}


def redrive(event: dict) -> dict:
    """Move dead letters back to the delivery queue, oldest SQS hands out first, up to `limit`. With
    `tenant_id`, other tenants' dead letters are left where they are (and offered again at once)."""
    limit = event.get("limit", REDRIVE_DEFAULT)
    if not isinstance(limit, int) or not 1 <= limit <= REDRIVE_MAX:
        raise OperatorError(f"limit: a whole number from 1 to {REDRIVE_MAX}")
    only = event.get("tenant_id")
    sqs = aws.client("sqs")
    dead_letters = queueing.url(queueing.DEAD_LETTERS)
    moved = left = 0
    seen: set[str] = set()
    while moved < limit:
        answer = sqs.receive_message(QueueUrl=dead_letters, MaxNumberOfMessages=10,
                                     WaitTimeSeconds=0, VisibilityTimeout=30)
        batch = [m for m in answer.get("Messages", []) if m["MessageId"] not in seen]
        if not batch:
            break
        for message in batch:
            seen.add(message["MessageId"])
            found = queueing.parse(message.get("Body") or "")
            if found is None or (only and found["tenant_id"] != only) or moved >= limit:
                sqs.change_message_visibility(QueueUrl=dead_letters,
                                              ReceiptHandle=message["ReceiptHandle"], VisibilityTimeout=0)
                left += 1
                continue
            queueing.send(found["tenant_id"], found["event_id"], [found["endpoint_id"]])
            sqs.delete_message(QueueUrl=dead_letters, ReceiptHandle=message["ReceiptHandle"])
            moved += 1
    return {"ok": True, "moved": moved, "left": left}


ACTIONS = {"stats": stats, "endpoints": list_endpoints, "replay": replay, "redrive": redrive}


def run(event: dict) -> dict:
    action = ACTIONS.get(event.get("action"))
    if action is None:
        return {"ok": False, "error": f"unknown action {event.get('action')!r}; known: {', '.join(sorted(ACTIONS))}"}
    try:
        return action(event)
    except OperatorError as exc:
        return {"ok": False, "error": str(exc)}
