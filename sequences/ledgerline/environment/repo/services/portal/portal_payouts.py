"""GET /accounts/{account_id}/payouts (docs/api-portal.md): the account's paidout ledger account's
payout entries, newest first, with the run from the payout's client reference
(`payout-<run id>-<account>`). A returned payout stays listed (a return posts nothing); when the
note the returns function put on its entries names a return, it shows `returned` and `return_id`.
"""

from __future__ import annotations

import re

import portal_pages
from common import accounts, ledger_read

KIND = "payouts"
_RETURN = re.compile(r"payout_returns (\S+)")


def run_of(client_ref: str, account_id: str) -> str | None:
    prefix, suffix = "payout-", f"-{account_id}"
    if client_ref and client_ref.startswith(prefix) and client_ref.endswith(suffix):
        return client_ref[len(prefix):-len(suffix)] or None
    return None


def item(entry: dict, account_id: str, currency: str) -> dict:
    out = {"payout_ref": entry["txn_ref"], "amount": int(entry["amount"]), "currency": currency,
           "posted_at": entry["posted_at"], "run_id": run_of(entry.get("client_ref", ""), account_id),
           "seq": int(entry["seq"]), "returned": False}
    found = _RETURN.findall(entry.get("note") or "")
    if found:
        out.update(returned=True, return_id=found[-1])
    return out


def payouts(event, account_id: str, merchant: dict) -> dict:
    size = portal_pages.limit(event)
    since, until = portal_pages.window(event)
    before = portal_pages.read_cursor(event, KIND, account_id)
    currency = portal_pages.currency_of(merchant, account_id)
    ledger_account = accounts.ledger_account(account_id, "payout_clearing")
    items = []
    for entry in reversed(ledger_read.entries(ledger_account)):
        if before is not None and int(entry["seq"]) >= int(before):
            continue
        if entry.get("txn_type") != "payout" or entry.get("side") != "credit":
            continue
        if until and entry["posted_at"][:10] > until:
            continue
        if since and entry["posted_at"][:10] < since:
            break
        items.append(item(entry, account_id, currency))
        if len(items) > size:
            break
    shown, cursor = portal_pages.page(items, size, KIND, account_id, lambda row: row["seq"])
    return {"account_id": account_id, "currency": currency, "payouts": shown, "next_cursor": cursor}
