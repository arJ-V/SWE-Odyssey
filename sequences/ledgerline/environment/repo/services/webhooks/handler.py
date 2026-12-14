"""ll-webhooks: signed webhooks to merchants' endpoints, made from ledger-bus (docs/api-webhooks.md).

Invoked by rule `ll-webhooks-events` (the detail-types contracts/webhooks/topics.yaml makes topics
from; read with common/events.parse), by rule `ll-webhooks-retry` (`{"retry_due": true}`, every five
minutes), and directly by `ledgerctl webhooks` (`{"action": ..., "operator": <team>}`). An event it
cannot read is logged and answered, not raised: EventBridge would only deliver it again.
"""

from __future__ import annotations

import json
import logging

import webhook_deliveries
import webhook_endpoints
from common import events, metrics, timeutil

log = logging.getLogger()
log.setLevel(logging.INFO)

# Metric (common/metrics.py) <- key of webhook_deliveries' counts.
DELIVERY_METRICS = {"WebhookDeliveries": "deliveries", "WebhooksDelivered": "delivered", "WebhooksRetrying": "retrying",
                    "WebhooksFailed": "failed", "WebhooksIncomplete": "incomplete"}
RETRY_METRICS = {"WebhooksDelivered": "delivered", "WebhooksRetrying": "retrying", "WebhooksFailed": "failed",
                 "WebhookAttemptsBusy": "busy"}


def on_event(event: dict) -> dict:
    detail_type = event.get("detail-type", "")
    detail = event.get("detail") or {}
    if isinstance(detail, str):
        detail = json.loads(detail)
    try:
        detail = events.parse(detail_type, detail)
    except events.EventRejected as exc:
        log.warning("not read: %s", exc)
        return {"read": False, "error": "event_rejected", "detail": str(exc)}
    counts = webhook_deliveries.deliver_event(detail_type, detail, timeutil.now_iso())
    log.info("%s: %s", detail_type, json.dumps(counts, sort_keys=True))
    metrics.emit("ll-webhooks", metrics.counts_of(counts, DELIVERY_METRICS), Trigger="event")
    return dict(counts, read=True)


def _endpoint_answer(row: dict, secret: str | None = None) -> dict:
    out = {"endpoint": webhook_endpoints.shown(row)}
    if secret is not None:
        out["secret"] = secret
    return out


def _register(event: dict) -> dict:
    row, secret = webhook_endpoints.register(event.get("merchant_id", ""), operator=event.get("operator", ""),
                                             kind=event.get("kind", "https"), url=event.get("url", ""),
                                             topics=event.get("topics"), description=event.get("description", ""))
    return _endpoint_answer(row, secret)


def _disable(event: dict) -> dict:
    return _endpoint_answer(webhook_endpoints.disable(event.get("endpoint_id", ""), operator=event.get("operator", ""),
                                                      reason=event.get("reason", "")))


def _enable(event: dict) -> dict:
    return _endpoint_answer(webhook_endpoints.enable(event.get("endpoint_id", ""), operator=event.get("operator", "")))


def _rotate(event: dict) -> dict:
    row, secret = webhook_endpoints.rotate(event.get("endpoint_id", ""), operator=event.get("operator", ""))
    return _endpoint_answer(row, secret)


def _reveal(event: dict) -> dict:
    row, secret = webhook_endpoints.reveal(event.get("endpoint_id", ""), operator=event.get("operator", ""))
    return _endpoint_answer(row, secret)


def _pull(event: dict) -> dict:
    endpoint = webhook_endpoints.require(event.get("endpoint_id", ""))
    limit = max(1, min(int(event.get("limit", 25)), 100))
    return {"endpoint_id": endpoint["endpoint_id"], "deliveries": webhook_deliveries.pull(endpoint, timeutil.now_iso(), limit=limit)}


def _ack(event: dict) -> dict:
    endpoint = webhook_endpoints.require(event.get("endpoint_id", ""))
    return webhook_deliveries.ack(endpoint["endpoint_id"], list(event.get("deliveries") or []), timeutil.now_iso())


def _redeliver(event: dict) -> dict:
    webhook_endpoints.check_operator(event.get("operator", ""))
    row = webhook_deliveries.redeliver(event.get("delivery_id", ""), operator=event["operator"], now=timeutil.now_iso())
    return {"delivery": webhook_deliveries.shown(row)}


ACTIONS = {
    "register": _register, "disable": _disable, "enable": _enable, "rotate": _rotate,
    "reveal": _reveal, "pull": _pull, "ack": _ack, "redeliver": _redeliver,
}


def on_action(event: dict) -> dict:
    action = ACTIONS.get(event.get("action"))
    if action is None:
        return {"error": "unknown_action", "detail": f"actions: {', '.join(sorted(ACTIONS))}"}
    try:
        answer = action(event)
    except webhook_endpoints.Refused as refused:
        return {"error": refused.code, "detail": refused.detail}
    except webhook_deliveries.Busy as busy:
        return {"error": "changed_meanwhile", "detail": f"{busy} changed while this was done; try again"}
    log.info("action %s by %s", event.get("action"), event.get("operator", "-"))
    return answer


def lambda_handler(event, context):
    if "detail-type" in event:
        return on_event(event)
    if event.get("retry_due"):
        counts = webhook_deliveries.retry_due(timeutil.now_iso())
        log.info("retry: %s", json.dumps(counts, sort_keys=True))
        metrics.emit("ll-webhooks", metrics.counts_of(counts, RETRY_METRICS), Trigger="retry")
        return counts
    return on_action(event)
