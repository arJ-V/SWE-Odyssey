"""Building one statement from the ledger."""

from __future__ import annotations

from common import accounts, ledger_read, money

# Entry types that appear on a statement.
STATEMENT_TXN_TYPES = ("capture",)


def load(account_id: str) -> tuple[dict | None, list[dict]]:
    """(balances row, entries) of the merchant account's pending ledger account; (None, []) when it does not exist."""
    ledger_account = accounts.ledger_account(account_id, "merchant_pending")
    row = ledger_read.balance_row(ledger_account)
    return (row, ledger_read.entries(ledger_account)) if row else (None, [])


def build(account_id: str, date: str, loaded: tuple[dict | None, list[dict]] | None = None) -> dict | None:
    """The statement of a merchant account for one day (YYYY-MM-DD), or None when the day has no lines.
    `loaded` is the result of load() when the caller builds several days of one account."""
    row, entries = loaded if loaded is not None else load(account_id)
    if row is None:
        return None
    lines, credit, debit = [], 0, 0
    for entry in entries:
        if entry["txn_type"] not in STATEMENT_TXN_TYPES or entry["posted_at"][:10] != date:
            continue
        lines.append({
            "seq": entry["seq"],
            "posted_at": entry["posted_at"],
            "type": entry["txn_type"],
            "txn_ref": entry["txn_ref"],
            "side": entry["side"],
            "amount": entry["amount"],
            "payer_ref": entry.get("payer_ref", ""),
        })
        if entry["side"] == "credit":
            credit += entry["amount"]
        else:
            debit += entry["amount"]
    if not lines:
        return None
    return {
        "account_id": account_id,
        "merchant_id": row.get("merchant_id", ""),
        "date": date,
        "currency": money.DEFAULT_CURRENCY,
        "lines": lines,
        "totals": {"credit": credit, "debit": debit},
    }
