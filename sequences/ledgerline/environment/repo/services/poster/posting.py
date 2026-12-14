"""Posting one request: idempotency, the handler for its transaction type, the event."""

from __future__ import annotations

import logging

import capture
import maintenance
import payout
from errors import Rejected
from common import events, idempotency, posting_rules, registry, schema

log = logging.getLogger()


# transaction type -> function(request) returning (result, event) where event is
# (detail-type, detail) or None. Every type here needs a rule in contracts/posting_rules.yaml.
HANDLERS = {
    "capture": capture.post,
    "payout": payout.post,
    "maintenance": maintenance.apply,
}


def process(request: dict) -> dict:
    schema.check(request, registry.load_json("posting_request.schema.json"))
    txn_type = request["txn_type"]
    posting_rules.rule(txn_type)
    handler = HANDLERS.get(txn_type)
    if handler is None:
        raise posting_rules.RuleError(f"ll-poster has no handler for transaction type {txn_type!r}")

    key = idempotency.key_for(request)
    previous = idempotency.lookup(key)
    if previous:
        log.info("request %s was already handled as %s", key, previous.get("txn_ref"))
        return previous["result"]

    try:
        result, event = handler(request)
    except Rejected as exc:
        result, event = {"status": "rejected", "reason": exc.reason, "txn_ref": request["txn_ref"]}, None
    idempotency.remember(key, request, result, status=result["status"])
    if event:
        events.publish(*event)
    return result
