"""The capture handler: money from the processor to the merchant, less the fee its terms set."""

from __future__ import annotations

from errors import Rejected
from common import accounts, events, fees, ledger_read, ledger_write, posting_rules, settings, terms


def entries_for(request: dict, legs: list[dict]) -> list[dict]:
    """Ledger entries for the legs of one transaction of `request`."""
    out = []
    for number, leg in enumerate(legs, 1):
        entry = {
            "account_id": accounts.ledger_account(request["account_id"], leg["role"]),
            "entry_id": f"{request['txn_ref']}:{number}",
            "txn_ref": request["txn_ref"],
            "txn_type": request["txn_type"],
            "leg": leg["role"],
            "side": leg["side"],
            "amount": leg["amount"],
            "merchant_id": request["merchant_id"],
            "account": request["account_id"],
            "client_ref": request["client_ref"],
            "posted_at": request["accepted_at"],
        }
        if request.get("payer_ref") and leg["role"] == "merchant_pending":
            entry["payer_ref"] = request["payer_ref"]
        if request.get("processor_ref"):
            entry["processor_ref"] = request["processor_ref"]
        out.append(entry)
    return out


def account_attrs(request: dict) -> dict:
    """What a ledger account's balances row records about itself when it is first used."""
    return {ledger_account: {"merchant_id": request["merchant_id"], "account": request["account_id"], "role": role}
            for role, ledger_account in accounts.family(request["account_id"]).items()}


def header(request: dict, **extra) -> dict:
    """The transactions row of a posted request."""
    row = {
        "txn_ref": request["txn_ref"],
        "txn_type": request["txn_type"],
        "merchant_id": request["merchant_id"],
        "account_id": request["account_id"],
        "client_ref": request["client_ref"],
        "amount": request["amount"],
        "posted_at": request["accepted_at"],
        "status": "posted",
    }
    if request.get("processor_ref"):
        row["processor_ref"] = request["processor_ref"]
    row.update(extra)
    return {"Put": {"TableName": settings.TRANSACTIONS_TABLE, "Item": ledger_write.to_item(row)}}


def result_of(request: dict, written: list[dict], **extra) -> dict:
    return dict({"status": "posted", "txn_ref": request["txn_ref"], "entries": written}, **extra)


def post(request: dict):
    for name in ("amount", "payer_ref"):
        if name not in request:
            raise posting_rules.RuleError(f"a capture request needs {name}")
    owner = ledger_read.balance_row(accounts.ledger_account(request["account_id"], "merchant_pending"))
    if owner and owner.get("merchant_id") != request["merchant_id"]:
        raise Rejected("account_mismatch")
    merchant_terms = terms.lookup(request["merchant_id"])
    if merchant_terms is None:
        raise Rejected("merchant_not_onboarded")

    gross = request["amount"]
    fee = fees.fee_for(gross, merchant_terms)
    legs = posting_rules.legs("capture", {"gross": gross, "fee": fee})
    detail = events.build("EntryPosted", {
        "txn_ref": request["txn_ref"],
        "txn_type": "capture",
        "merchant_id": request["merchant_id"],
        "account_id": request["account_id"],
        "client_ref": request["client_ref"],
        "amount": gross,
        "fee": fee,
        "payer_ref": request["payer_ref"],
        "posted_at": request["accepted_at"],
    })
    detail.pop("version")
    written = ledger_write.post(entries_for(request, legs),
                                extra_ops=[("transaction", header(request, fee=fee, channel="api"))],
                                account_attrs=account_attrs(request))
    return result_of(request, written, fee=fee), ("EntryPosted", detail)
