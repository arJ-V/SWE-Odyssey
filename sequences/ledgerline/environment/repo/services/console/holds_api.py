"""Payout holds (ADR-0011): place, update, lift, list."""

from __future__ import annotations

import uuid

from audit import Invalid, record_op
from common import aws, holds, merchants, settings, timeutil
from common.ledger_write import to_item


def list_holds(request) -> tuple[int, dict]:
    merchant_id = request.query.get("merchant_id")
    found = holds.for_merchant(merchant_id) if merchant_id else holds.all_holds()
    if request.query.get("active") in ("true", "1"):
        found = [hold for hold in found if hold.get("active")]
    return 200, {"holds": sorted(found, key=lambda h: (h["merchant_id"], h["placed_at"]))}


def show(request) -> tuple[int, dict]:
    hold = holds.get(request.path.get("hold_id", ""))
    if hold is None:
        raise Invalid(404, "not_found")
    return 200, hold


def place(request) -> tuple[int, dict]:
    """{"merchant_id", "reason", "case"?}: payouts of the merchant stop until the hold is lifted."""
    body = request.body
    if merchants.get(body.get("merchant_id") or "") is None:
        raise Invalid(404, "unknown_merchant")
    if not isinstance(body.get("reason"), str) or not body["reason"].strip():
        raise Invalid(400, "invalid_request", "a hold needs a reason")
    now = timeutil.now_iso()
    hold = {"hold_id": f"hold_{uuid.uuid4().hex[:10]}", "merchant_id": body["merchant_id"], "placed_at": now,
            "placed_by": request.operator, "reason": body["reason"].strip(), "active": True, "updated_at": now,
            "updated_by": request.operator,
            "history": [{"at": now, "by": request.operator, "action": "placed", "reason": body["reason"].strip()}]}
    if body.get("case"):
        hold["case"] = str(body["case"])
    aws.client("dynamodb").transact_write_items(TransactItems=[
        {"Put": {"TableName": settings.HOLDS_TABLE, "Item": to_item(hold)}},
        record_op(request.operator, f"hold:{hold['hold_id']}", "hold.placed",
                  {"merchant_id": hold["merchant_id"], "reason": hold["reason"]}, now),
    ])
    return 201, hold


def _change(request, hold: dict, action: str, changes: dict, detail: dict) -> dict:
    now = timeutil.now_iso()
    entry = dict({"at": now, "by": request.operator, "action": action}, **detail)
    updated = dict(hold, **changes, updated_at=now, updated_by=request.operator,
                   history=list(hold.get("history") or []) + [entry])
    aws.client("dynamodb").transact_write_items(TransactItems=[
        {"Put": {"TableName": settings.HOLDS_TABLE, "Item": to_item(updated),
                 "ConditionExpression": "updated_at = :u", "ExpressionAttributeValues": to_item({":u": hold["updated_at"]})}},
        record_op(request.operator, f"hold:{hold['hold_id']}", f"hold.{action}",
                  dict({"merchant_id": hold["merchant_id"]}, **detail), now),
    ])
    return updated


def update(request) -> tuple[int, dict]:
    """{"reason"?, "case"?}: the team that placed a hold restates it."""
    hold = holds.get(request.path.get("hold_id", ""))
    if hold is None:
        raise Invalid(404, "not_found")
    changes = {k: str(v).strip() for k, v in request.body.items() if k in ("reason", "case") and str(v).strip()}
    if not changes:
        raise Invalid(400, "invalid_request", "nothing to change")
    return 200, _change(request, hold, "updated", changes, {k: v for k, v in changes.items()})


def lift(request) -> tuple[int, dict]:
    """{"note"?}: payouts of the merchant resume unless it has another active hold."""
    hold = holds.get(request.path.get("hold_id", ""))
    if hold is None:
        raise Invalid(404, "not_found")
    if not hold.get("active"):
        raise Invalid(409, "not_active")
    now = timeutil.now_iso()
    detail = {"note": str(request.body.get("note", ""))} if request.body.get("note") else {}
    return 200, _change(request, hold, "lifted", {"active": False, "lifted_at": now, "lifted_by": request.operator}, detail)
