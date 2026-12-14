"""The merchant balance report (docs/runbooks/finance-merchant-balances.md).

What every merchant account held at the end of a day (UTC), per account role, computed from the
entries: the balance of a ledger account is its credits less its debits (as in `balances`), of
the entries posted up to the end of the day. One column per role of contracts/posting_rules.yaml,
so a role the rules gain is a column of the report without a change here. The platform's own
ledger accounts are reported beside the merchants, one row each.

The report says what the entries say. It never reads `balances.balance`: the difference between
the two is the reconciler's (docs/runbooks/reconciliation.md), and a report that copied the
balance would hide it.
"""

from __future__ import annotations

from common import accounts, ledger_write


def _movement(entries: list[dict], day: str) -> dict:
    """opening (end of the day before), credit and debit on the day, closing (end of the day)."""
    opening = credit = debit = 0
    for entry in entries:
        posted = str(entry.get("posted_at", ""))[:10]
        if posted < day:
            opening += ledger_write.signed(entry)
        elif posted == day:
            if entry["side"] == "credit":
                credit += int(entry["amount"])
            else:
                debit += int(entry["amount"])
    return {"opening": opening, "credit": credit, "debit": debit, "closing": opening + credit - debit}


def build(day: str, view, merchant_id: str | None = None) -> dict:
    """The merchant balances at the end of `day`, for every merchant or one."""
    roles = accounts.roles()
    rows, detail = [], []
    totals: dict[str, dict[str, int]] = {}
    for merchant, account in view.merchant_accounts(merchant_id):
        currency = view.account_currency(account, merchant)
        row = {"merchant_id": merchant, "account": account, "currency": currency}
        moved = {}
        for role, suffix in roles.items():
            values = _movement(view.entries(accounts.ledger_account(account, role)), day)
            row[suffix] = values["closing"]
            moved[suffix] = values
            per_currency = totals.setdefault(currency, {})
            per_currency[suffix] = per_currency.get(suffix, 0) + values["closing"]
        rows.append(row)
        detail.append({"merchant_id": merchant, "account": account, "currency": currency, "roles": moved})

    platform = []
    if merchant_id is None:
        for ledger_account in view.platform_accounts():
            values = _movement(view.entries(ledger_account), day)
            platform.append(dict({"ledger_account": ledger_account,
                                  "currency": view.platform_currency(ledger_account)}, **values))

    return {
        "report": "merchant_balances",
        "day": day,
        "merchant": merchant_id,
        "roles": {role: suffix for role, suffix in roles.items()},
        "rows": rows,
        "detail": detail,
        "platform": platform,
        "totals": [dict({"currency": currency}, **values) for currency, values in sorted(totals.items())],
    }


def tables(report: dict) -> dict:
    return {"merchant_balances": (report["rows"], None), "platform_balances": (report["platform"], None)}

