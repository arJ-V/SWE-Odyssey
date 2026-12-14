"""Ledger events for the webhook tests, built the way producers build them (common/events.build).

A detail is filled from the detail-type's current schema: the values a test gives (those the schema
has), then a plausible value for every other required property. So the tests publish what the
catalog says producers publish today, whichever version that is.
"""

from __future__ import annotations

import itertools

from common import events

_counter = itertools.count(1)


def _sample(name: str, spec: dict):
    if "const" in spec:
        return spec["const"]
    if spec.get("enum"):
        return spec["enum"][0]
    kind = spec.get("type")
    if kind == "integer":
        return max(int(spec.get("minimum", 1)), 1)
    if kind == "array":
        item = spec.get("items") or {}
        return [{key: _sample(key, value) for key, value in (item.get("properties") or {}).items()
                 if key in (item.get("required") or ())}] if item.get("type") == "object" else []
    if kind == "object":
        return {}
    pattern = spec.get("pattern", "")
    if "[A-Z]{3}" in pattern:
        return "USD"
    if "T\\d{2}" in pattern or name.endswith("_at"):
        return "2027-04-12T06:00:00Z"
    if "\\d{4}-\\d{2}-\\d{2}$" in pattern or name in ("through", "date"):
        return "2027-04-11"
    return f"{name}-{next(_counter)}"


def detail(detail_type: str, **given) -> dict:
    schema = events.schema_for(detail_type, events.current_version(detail_type))
    properties = schema.get("properties") or {}
    out = {key: value for key, value in given.items() if key in properties}
    for name in schema.get("required") or ():
        if name not in out and name != "version":
            out[name] = _sample(name, properties.get(name) or {})
    return events.build(detail_type, out)


def payout_sent(merchant: str, account: str, amount: int = 5000, txn_ref: str | None = None, **extra) -> dict:
    return detail("PayoutSent", txn_ref=txn_ref or f"pay_{next(_counter):020d}", merchant_id=merchant, account_id=account,
                  amount=amount, rail="bank", run_id="weekly-2027-04-12", posted_at="2027-04-12T06:00:02Z", **extra)


def settlement_completed(merchant: str, through: str = "2027-04-11", **extra) -> dict:
    return detail("SettlementCompleted", settlement_ref=f"stl_{merchant}_{through}", merchant_id=merchant, through=through,
                  nets=[{"currency": "USD", "net": 12345}], **extra)


def capture_posted(merchant: str, account: str, amount: int = 2000, **extra) -> dict:
    values = dict(txn_ref=f"cap_{next(_counter):020d}", txn_type="capture", merchant_id=merchant, account_id=account,
                  client_ref=f"ord-{next(_counter)}", amount=amount, fee=30, payer_ref="card_000011112222",
                  posted_at="2027-04-12T09:15:00Z")
    values.update(extra)
    return detail("EntryPosted", **values)
