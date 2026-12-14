"""GET /accounts: the merchant's merchant accounts, as onboarding recorded them (docs/api-portal.md).

The dashboard's account picker. It shows what the merchant's record in `merchants` lists for each
account (currency, when it was opened, its zone when one was recorded) and the merchant's own
status; nothing from the ledger. An account the record lists is the merchant's whether or not
anything was posted to it yet.
"""

from __future__ import annotations

SHOWN = ("account_id", "currency", "opened_at", "timezone", "status", "closed_at")


def accounts(event, merchant: dict) -> dict:
    rows = []
    for account in merchant.get("accounts") or []:
        row = {key: account[key] for key in SHOWN if account.get(key) is not None}
        row.setdefault("currency", merchant.get("currency", "USD"))
        row.setdefault("status", "open")
        rows.append(row)
    return {"merchant_id": merchant["merchant_id"], "name": merchant.get("name", ""),
            "status": merchant.get("status", "active"), "timezone": merchant.get("timezone", "UTC"),
            "accounts": sorted(rows, key=lambda row: row["account_id"])}
