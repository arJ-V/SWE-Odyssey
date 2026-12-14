"""Sending returned payouts again (docs/runbooks/payouts-returns.md).

ll-payout-returns records every payout a rail sends back in `payout_returns` (one row per returned
payment reference). A returned payout's money never left the ledger's `paidout` account (paid out,
waiting for the rail's confirmation; contracts/posting_rules.yaml): the payout was posted once, and sending it
again is a new line in a payment file, not a new posting. So a return is not paid out of payable
again; the run sends the same amount again under a new payment reference (`rsd_...`).

A return is sent again by the next payout run that pays its merchant, when all of these hold:

- the return is `ready`: its reason is one the rail retries (`resend`), or finance has marked it
  ready after the merchant fixed its details (`ledgerctl payout-returns ready`);
- the merchant is active and has no active payout hold: the run decides that before it plans
  anything for the merchant (ADR-0011), the same for payouts and for returns sent again;
- the merchant account's pending balance is not negative (an account that owes more than it has
  earned is settled by finance first, `waiting: pending_negative`).

Claiming a return for a run is a conditional write on its row: a return is sent again by one run
only, and asking for the same run again sends the same returns under the same references.
"""

from __future__ import annotations

import uuid

import rails
from botocore.exceptions import ClientError
from common import accounts, aws, ledger_read, timeutil
from common.ledger_write import from_item, to_item

RETURNS_TABLE = "payout_returns"
RETURNS_BY_MERCHANT = "by_merchant"
RETURNS_BY_RESEND_REF = "by_resend_ref"

READY, WAITING, RESENT, CLOSED = "ready", "waiting", "resent", "closed"
STATUSES = (READY, WAITING, RESENT, CLOSED)


def for_merchant(merchant_id: str) -> list[dict]:
    """Every return of the merchant, oldest first."""
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": RETURNS_TABLE, "IndexName": RETURNS_BY_MERCHANT,
                     "KeyConditionExpression": "merchant_id = :m", "ExpressionAttributeValues": {":m": {"S": merchant_id}}}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.query(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: (row.get("recorded_at", ""), row["return_id"]))


def sendable(row: dict, run_id: str) -> bool:
    """A return this run may send: ready, or already claimed by this same run (asked for again)."""
    return row.get("status") == READY or (row.get("status") == RESENT and row.get("resend_run") == run_id)


def _pending_balance(account_id: str) -> int:
    row = ledger_read.balance_row(accounts.ledger_account(account_id, "merchant_pending")) or {}
    return int(row.get("balance", 0))


def plan(merchant: dict, merchant_terms: dict, run_id: str) -> tuple[list[dict], list[dict]]:
    """(lines to send again, returns left waiting with why) for a merchant the run pays.

    The caller has already decided the merchant is paid by this run (active, no active hold). Each
    line has what services/payouts/files.py writes: account, payment reference, amount, currency and
    rail, plus the return it sends again.
    """
    lines, waiting = [], []
    own_accounts = {account["account_id"] for account in merchant.get("accounts") or []}
    pending: dict[str, int] = {}
    for row in for_merchant(merchant["merchant_id"]):
        if not sendable(row, run_id):
            continue
        account_id = row["account_id"]
        if account_id not in own_accounts:
            waiting.append({"return_id": row["return_id"], "account_id": account_id, "why": "account_not_on_merchant"})
            continue
        if account_id not in pending:
            pending[account_id] = _pending_balance(account_id)
        if pending[account_id] < 0:
            waiting.append({"return_id": row["return_id"], "account_id": account_id, "why": "pending_negative"})
            continue
        rail, why = rails.route(merchant_terms.get("payout_rail"), row.get("currency") or merchant_terms.get("currency", "USD"))
        if rail is None:
            waiting.append({"return_id": row["return_id"], "account_id": account_id, "why": why})
            continue
        lines.append({"merchant_id": row["merchant_id"], "account_id": account_id, "amount": int(row["amount"]),
                      "currency": row.get("currency") or "USD", "rail": rail, "return_id": row["return_id"],
                      "payout_ref": row.get("payout_ref", row["return_id"]),
                      "txn_ref": row.get("resend_ref") if row.get("status") == RESENT else f"rsd_{uuid.uuid4().hex[:20]}"})
    return lines, waiting


def claim(line: dict, run_id: str) -> dict | None:
    """Mark the return as sent again by this run under the line's reference. Returns the line as
    claimed (with the reference on record), or None when another run claimed it first."""
    now = timeutil.now_iso()
    entry = {"at": now, "by": "ll-payouts", "action": "resent", "detail": {"run_id": run_id, "resend_ref": line["txn_ref"],
                                                                          "rail": line["rail"]}}
    try:
        answer = aws.client("dynamodb").update_item(
            TableName=RETURNS_TABLE, Key={"return_id": {"S": line["return_id"]}},
            UpdateExpression="SET #s = :resent, resend_ref = if_not_exists(resend_ref, :ref), resend_run = :run, "
                             "resent_at = if_not_exists(resent_at, :now), resend_rail = :rail, "
                             "#h = list_append(if_not_exists(#h, :empty), :entry)",
            ConditionExpression="#s = :ready OR (#s = :resent AND resend_run = :run)",
            ExpressionAttributeNames={"#s": "status", "#h": "history"},
            ExpressionAttributeValues=to_item({":resent": RESENT, ":ready": READY, ":ref": line["txn_ref"], ":run": run_id,
                                               ":now": now, ":rail": line["rail"], ":empty": [], ":entry": [entry]}),
            ReturnValues="ALL_NEW")
    except ClientError as exc:
        if aws.error_code(exc) == "ConditionalCheckFailedException":
            return None
        raise
    row = from_item(answer["Attributes"])
    return dict(line, txn_ref=row["resend_ref"], resend_run=row["resend_run"])


def claim_all(lines: list[dict], run_id: str) -> list[dict]:
    claimed = []
    for line in lines:
        done = claim(line, run_id)
        if done is not None:
            claimed.append(done)
    return claimed


def summary(line: dict) -> dict:
    """How a run's answer lists a return it sent again."""
    return {"merchant_id": line["merchant_id"], "account_id": line["account_id"], "amount": line["amount"],
            "currency": line["currency"], "rail": line["rail"], "txn_ref": line["txn_ref"], "return_id": line["return_id"]}
