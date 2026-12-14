"""Maintenance postings (ADR-0018): declared changes to existing entries that move no money.

A maintenance request is a posting request of type `maintenance` with an `operation` and what
it applies to:

    {"txn_type": "maintenance", "operation": "annotate", "ledger_account": "example-main.pending",
     "seq": 12, "note": "...", ...}

What an amendment may set and remove is what the `maintenance` rule in
contracts/posting_rules.yaml lists; ledger_write.amend() enforces it. Each operation records its
result in the request's `transactions` row.
"""

from __future__ import annotations

from errors import Rejected
from common import accounts, aws, ledger_read, ledger_write, settings


def _record(request: dict, **result) -> None:
    """The request's transactions row."""
    aws.client("dynamodb").put_item(TableName=settings.TRANSACTIONS_TABLE, Item=ledger_write.to_item(dict({
        "txn_ref": request["txn_ref"], "txn_type": "maintenance", "operation": request["operation"],
        "merchant_id": request["merchant_id"], "account_id": request["account_id"], "client_ref": request["client_ref"],
        "posted_at": request["accepted_at"], "status": "applied"}, **result)))


def annotate(request: dict) -> dict:
    """Set the `note` of one entry (support's explanation of an entry, shown to finance)."""
    ledger_account, seq, note = request.get("ledger_account"), request.get("seq"), request.get("note")
    if not isinstance(ledger_account, str) or not isinstance(seq, int) or not isinstance(note, str) or not note:
        raise Rejected("invalid_maintenance_request")
    if accounts.split(ledger_account)[0] != request["account_id"] and not accounts.is_platform(ledger_account):
        raise Rejected("invalid_maintenance_request")
    if ledger_read.entry(ledger_account, seq) is None:
        raise Rejected("no_such_entry")
    ledger_write.amend("maintenance", ledger_account, seq, set_attrs={"note": note})
    return {"ledger_account": ledger_account, "seq": seq}


# operation -> function(request) returning its result
OPERATIONS = {
    "annotate": annotate,
}


def apply(request: dict):
    operation = OPERATIONS.get(request.get("operation"))
    if operation is None:
        raise Rejected("unknown_maintenance_operation")
    result = operation(request)
    _record(request, result=result)
    return {"status": "applied", "txn_ref": request["txn_ref"], "operation": request["operation"], "result": result}, None
