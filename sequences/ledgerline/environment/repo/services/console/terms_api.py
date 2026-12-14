"""Merchant terms: pricing fields (sales, finance) and contract clauses (legal), ADR-0010."""

from __future__ import annotations

from audit import Invalid, record_op
from common import aws, settings, terms, timeutil
from common.ledger_write import to_item

PRICING_FIELDS = {"fee_bps": int, "fee_min": int, "fee_cap": (int, type(None)), "dispute_fee": int,
                  "payout_schedule": str}


def show(request) -> tuple[int, dict]:
    found = terms.lookup(request.path.get("merchant_id", ""), fresh=True)
    if found is None:
        raise Invalid(404, "not_found")
    return 200, found


def _write(request, current: dict, changed: dict, action: str, detail: dict) -> dict:
    now = timeutil.now_iso()
    updated = dict(current, **changed, version=int(current.get("version", 1)) + 1, updated_by=request.operator,
                   updated_at=now)
    aws.client("dynamodb").transact_write_items(TransactItems=[
        {"Put": {"TableName": settings.TERMS_TABLE, "Item": to_item(updated),
                 "ConditionExpression": "#v = :v", "ExpressionAttributeNames": {"#v": "version"},
                 "ExpressionAttributeValues": to_item({":v": current.get("version", 1)})}},
        record_op(request.operator, f"terms:{current['merchant_id']}", action, dict(detail, version=updated["version"]), now),
    ])
    return updated


def update(request) -> tuple[int, dict]:
    current = terms.lookup(request.path.get("merchant_id", ""), fresh=True)
    if current is None:
        raise Invalid(404, "not_found")
    changed = {}
    for name, value in request.body.items():
        kind = PRICING_FIELDS.get(name)
        if kind is None or isinstance(value, bool) or not isinstance(value, kind):
            raise Invalid(400, "invalid_request", f"{name} cannot be set here")
        changed[name] = value
    if not changed:
        raise Invalid(400, "invalid_request", "nothing to change")
    return 200, _write(request, current, changed, "terms.update", {"fields": sorted(changed)})


def set_clauses(request) -> tuple[int, dict]:
    """Legal records the agreement's clauses as worded: {"clauses": {"name": "text", ...}}. The
    console keeps the text as given; it does not interpret it."""
    if request.operator != "legal":
        raise Invalid(403, "forbidden", "only legal records contract clauses")
    current = terms.lookup(request.path.get("merchant_id", ""), fresh=True)
    if current is None:
        raise Invalid(404, "not_found")
    clauses = request.body.get("clauses")
    if not isinstance(clauses, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in clauses.items()):
        raise Invalid(400, "invalid_request", "clauses must map names to their text")
    contract = dict(current.get("contract") or {}, clauses=clauses)
    return 200, _write(request, current, {"contract": contract}, "terms.clauses", {"clauses": sorted(clauses)})
