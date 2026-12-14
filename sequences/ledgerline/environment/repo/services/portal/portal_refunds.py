"""GET /accounts/{account_id}/refunds (docs/api-portal.md).

A refund type is one whose posting rule turns the capture rule's legs over (same roles, every side
reversed; amount names do not matter). While no rule does, the list answers `"enabled": false`.
Each refund is read from its own legs: gross on the clearing account, fee given back on the fees
account, what left the merchant on pending. No payer is shown.
"""

from __future__ import annotations

import portal_pages
from common import accounts, ledger_read, posting_rules

KIND = "refunds"
CAPTURE_RULE = "capture"
_TURNED = {"debit": "credit", "credit": "debit"}


def _sides(rule: dict) -> set[tuple[str, str]]:
    return {(leg["role"], leg["side"]) for leg in rule.get("legs") or ()}


def refund_types() -> list[str]:
    """The transaction types whose posting rule turns the capture rule's legs over."""
    rules = posting_rules.rules()
    capture = rules.get(CAPTURE_RULE)
    if not capture or not capture.get("legs"):
        return []
    turned = {(role, _TURNED[side]) for role, side in _sides(capture)}
    return sorted(name for name, rule in rules.items() if name != CAPTURE_RULE and rule.get("legs") and _sides(rule) == turned)


def _by_txn(ledger_account: str, types: set[str]) -> dict[str, dict]:
    return {entry["txn_ref"]: entry for entry in ledger_read.entries(ledger_account) if entry.get("txn_type") in types}


def refunds(event, account_id: str, merchant: dict) -> dict:
    types = refund_types()
    currency = portal_pages.currency_of(merchant, account_id)
    if not types:
        return {"account_id": account_id, "currency": currency, "enabled": False, "refunds": [], "next_cursor": None}
    size = portal_pages.limit(event)
    since, until = portal_pages.window(event)
    before = portal_pages.read_cursor(event, KIND, account_id)
    wanted = set(types)
    clearing = accounts.ledger_account(account_id, "processor_clearing")
    pending = _by_txn(accounts.ledger_account(account_id, "merchant_pending"), wanted)
    fees = _by_txn(accounts.ledger_account(account_id, "platform_fees"), wanted)
    items = []
    for entry in reversed(ledger_read.entries(clearing)):
        if entry.get("txn_type") not in wanted:
            continue
        if before is not None and int(entry["seq"]) >= int(before):
            continue
        if not portal_pages.in_window(entry["posted_at"], since, until):
            if since and entry["posted_at"][:10] < since:
                break
            continue
        merchant_leg, fee_leg = pending.get(entry["txn_ref"]) or {}, fees.get(entry["txn_ref"]) or {}
        items.append({"refund_ref": entry["txn_ref"], "type": entry["txn_type"], "capture_ref": entry.get("capture_ref"),
                      "client_ref": entry.get("client_ref"), "amount": int(entry["amount"]),
                      "fee_returned": int(fee_leg.get("amount", 0)), "debited": int(merchant_leg.get("amount", 0)),
                      "currency": currency, "posted_at": entry["posted_at"], "seq": int(entry["seq"])})
        if len(items) > size:
            break
    shown, cursor = portal_pages.page(items, size, KIND, account_id, lambda row: row["seq"])
    return {"account_id": account_id, "currency": currency, "enabled": True, "refunds": shown, "next_cursor": cursor}
