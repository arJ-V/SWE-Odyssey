"""Delivering events: mv-webhooks as the consumer of `webhook-deliveries`.

For each message (queueing.py) the event and the endpoint are read, the body is signed with the
endpoint's secrets (signing.py) and posted (transport.py), and the attempt is kept (`delivery#`).

- **Delivered** (2xx): done; the endpoint's failure count starts again.
- **Failed**: the count goes up (DISABLE_AFTER in a row disables the endpoint); the message is hidden
  for its backoff and reported failed, so SQS offers it again. After the last attempt it is hidden
  briefly and the queue's redrive policy moves it to the dead letters.
- **Nothing to do** (endpoint deleted or disabled, event expired, not our message): kept as
  `skipped` where there is an endpoint, and done.

A failure of our own (table or KMS) is reported without a backoff and without counting against the
endpoint; SQS offers the message again after the queue's visibility timeout.
"""

from __future__ import annotations

import time

import queueing
import signing
import transport
from common import webhook_store

DISABLE_AFTER = 100
# Seconds a decrypted secret is reused within one container.
SECRET_CACHE_SEC = 300

_secrets: dict[tuple, tuple[float, list[str]]] = {}


def secrets_of(endpoint: dict, at: int) -> list[str]:
    """The secrets deliveries to the endpoint are signed with now, the current one first."""
    key = (endpoint["tenant_id"], endpoint["endpoint_id"], endpoint.get("secret_set_at"))
    cached = _secrets.get(key)
    if cached and time.monotonic() - cached[0] < SECRET_CACHE_SEC:
        found = cached[1]
    else:
        found = [webhook_store.unseal(endpoint)]
        if endpoint.get("previous_secret") is not None:
            found.append(webhook_store.unseal(endpoint, "previous_secret"))
        _secrets[key] = (time.monotonic(), found)
    if len(found) > 1 and at >= int(endpoint.get("previous_until") or 0):
        return found[:1]
    return found


def headers(event: dict, attempt: int, signature: str) -> dict[str, str]:
    return {signing.HEADER: signature, "MV-Webhook-Id": event["event_id"], "MV-Webhook-Event": event["type"],
            "MV-Webhook-Attempt": str(attempt)}


def attempt_once(endpoint: dict, event: dict, attempt: int, *, post=transport.post) -> transport.Outcome:
    at = webhook_store.now()
    body = event["payload"].encode()
    signature = signing.header(secrets_of(endpoint, at), at, body)
    return post(endpoint["url"], body, headers(event, attempt, signature))


def deliver(found: dict, attempt: int, receipt: str | None, *, post=transport.post, log=print) -> bool:
    """Handle one message. True when it is done (delivered, or nothing to do); False when SQS should
    offer it again."""
    tenant_id, event_id, endpoint_id = found["tenant_id"], found["event_id"], found["endpoint_id"]
    endpoint = webhook_store.endpoint(tenant_id, endpoint_id)
    if endpoint is None:
        return True
    event = webhook_store.event(tenant_id, event_id)
    base = {"endpoint_id": endpoint_id, "event_id": event_id, "attempt": attempt,
            "type": (event or {}).get("type", "?")}
    if event is None or endpoint.get("status") != webhook_store.ENABLED:
        reason = "event_expired" if event is None else "endpoint_disabled"
        webhook_store.record_attempt(tenant_id, dict(base, outcome="skipped", error=reason, duration_ms=0))
        return True
    outcome = attempt_once(endpoint, event, attempt, post=post)
    final = attempt >= queueing.MAX_ATTEMPTS
    webhook_store.record_attempt(tenant_id, dict(base, **outcome.record(), final=final and not outcome.delivered))
    at = webhook_store.now()
    if outcome.delivered:
        webhook_store.count_success(endpoint, at)
        return True
    if webhook_store.count_failure(endpoint, at, DISABLE_AFTER):
        log(f"[deliver] {tenant_id} {endpoint_id}: disabled after {DISABLE_AFTER} failed deliveries in a row")
    if receipt:
        queueing.hide(receipt, 1 if final else queueing.backoff(attempt))
    return False


def handle(event: dict, *, post=transport.post, log=print) -> dict:
    """An SQS batch: answer the messages that should come back (ReportBatchItemFailures)."""
    failures, counts = [], {"delivered_or_done": 0, "retry": 0, "unreadable": 0}
    for record in event.get("Records") or []:
        message_id = record.get("messageId")
        found = queueing.parse(record.get("body") or "")
        if found is None:
            counts["unreadable"] += 1
            log(f"[deliver] message {message_id} is not a delivery; dropped")
            continue
        attempt = int((record.get("attributes") or {}).get("ApproximateReceiveCount") or 1)
        try:
            done = deliver(found, attempt, record.get("receiptHandle"), post=post, log=log)
        except Exception as exc:  # noqa: BLE001 - ours, not the endpoint's: offered again as it is
            log(f"[deliver] {found['tenant_id']} {found['event_id']} -> {found['endpoint_id']}: "
                f"{type(exc).__name__}: {exc}")
            done = False
        if done:
            counts["delivered_or_done"] += 1
        else:
            counts["retry"] += 1
            failures.append({"itemIdentifier": message_id})
    return {"batchItemFailures": failures, "outcomes": counts}
