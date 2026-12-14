"""The payout handler: a merchant account's payable balance leaves for the merchant's bank or wallet.

ll-payouts decides what is paid (ADR-0011) and asks for it here, one request per merchant
account and run. The amount must still be payable when the request is posted.
"""

from __future__ import annotations

from errors import Rejected
from capture import account_attrs, entries_for, header, result_of
from common import accounts, events, ledger_read, ledger_write, posting_rules


def post(request: dict):
    amount = request.get("amount")
    if not isinstance(amount, int) or amount <= 0:
        raise posting_rules.RuleError("a payout request needs a positive amount")
    payable = ledger_read.balance_row(accounts.ledger_account(request["account_id"], "merchant_payable")) or {}
    if int(payable.get("balance", 0)) < amount:
        raise Rejected("insufficient_payable")
    legs = posting_rules.legs("payout", {"amount": amount})
    detail = events.build("PayoutSent", {
        "txn_ref": request["txn_ref"], "merchant_id": request["merchant_id"], "account_id": request["account_id"],
        "amount": amount, "rail": request.get("rail", "bank"), "run_id": request.get("run_id", ""),
        "posted_at": request["accepted_at"]})
    detail.pop("version")
    written = ledger_write.post(entries_for(request, legs),
                                extra_ops=[("transaction", header(request, rail=request.get("rail", "bank"),
                                                                  run_id=request.get("run_id", "")))],
                                account_attrs=account_attrs(request))
    return result_of(request, written), ("PayoutSent", detail)
