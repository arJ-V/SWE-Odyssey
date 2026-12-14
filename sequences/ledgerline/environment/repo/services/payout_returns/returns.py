"""Returned payouts (docs/runbooks/payouts-returns.md).

A rail returns a payout it could not deliver: in a returns file days after the payout, or at once,
as a rejected line of its acknowledgement. Either way record() keeps one row per returned payment
reference in `payout_returns`:

    return_id      the payment reference the rail returned: a payout's txn_ref (pay_...) or the
                   reference of an earlier return sent again (rsd_...)
    payout_ref     the payout the money belongs to (pay_...)
    resend_of      for a return of a payout sent again, the return it was sent again for
    merchant_id, account_id, rail, amount, currency
    kind           return | rejection
    reason, meaning, action      from contracts/payout_rails.yaml `return_reasons`
    returned_on, recorded_at, file, line
    checks         what did not agree with our records (amount, account, outside the returns window)
    status         ready (the next run sends it again) | waiting (for finance) | resent | closed
    history        every change: who, when, what

A return whose rail retries the reason is `ready` at once; any other reason, and any return whose
details do not agree with the payout, waits for finance (`ledgerctl payout-returns ready|close`).

The money of a returned payout stays where the payout put it (`paidout`): nothing is posted. The
payout's own two entries get a note through the maintenance path (annotate.py), so that anyone
reading the ledger sees the return next to the payout.
"""

from __future__ import annotations

import datetime as dt

import annotate
from botocore.exceptions import ClientError
from common import aws, ledger_read, merchants, timeutil
from common.ledger_write import from_item, to_item
from services.payouts import rails

RETURNS_TABLE = "payout_returns"
BY_MERCHANT = "by_merchant"
BY_RESEND_REF = "by_resend_ref"

READY, WAITING, RESENT, CLOSED = "ready", "waiting", "resent", "closed"


def get(return_id: str) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=RETURNS_TABLE, Key={"return_id": {"S": return_id}},
                                          ConsistentRead=True).get("Item")
    return from_item(item) if item else None


def by_resend_ref(ref: str) -> dict | None:
    """The return that was sent again under the reference `ref` (index by_resend_ref)."""
    answer = aws.client("dynamodb").query(TableName=RETURNS_TABLE, IndexName=BY_RESEND_REF,
                                          KeyConditionExpression="resend_ref = :r",
                                          ExpressionAttributeValues={":r": {"S": ref}})
    items = [from_item(item) for item in answer.get("Items", [])]
    return items[0] if items else None


def all_returns() -> list[dict]:
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": RETURNS_TABLE}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: (row.get("recorded_at", ""), row["return_id"]))


def payment(ref: str) -> dict | None:
    """What we sent under a payment reference, as the rail should know it:
    {payout_ref, resend_of, merchant_id, account_id, amount, rail, sent_at}, or None when the
    reference is not one of ours."""
    if ref.startswith("rsd_"):
        earlier = by_resend_ref(ref)
        if earlier is None:
            return None
        return {"payout_ref": earlier.get("payout_ref", earlier["return_id"]), "resend_of": earlier["return_id"],
                "merchant_id": earlier["merchant_id"], "account_id": earlier["account_id"], "amount": int(earlier["amount"]),
                "currency": earlier.get("currency"), "rail": earlier.get("resend_rail") or earlier.get("rail"),
                "sent_at": earlier.get("resent_at")}
    txn = ledger_read.transaction(ref)
    if txn is None or txn.get("txn_type") != "payout":
        return None
    return {"payout_ref": txn["txn_ref"], "resend_of": None, "merchant_id": txn["merchant_id"],
            "account_id": txn["account_id"], "amount": int(txn["amount"]), "currency": None,
            "rail": txn.get("rail") or rails.default_rail(), "sent_at": txn.get("posted_at"), "run_id": txn.get("run_id")}


def currency_of(account_id: str, merchant_id: str) -> str:
    """The currency of a merchant account: as its merchant record lists it, else the merchant's terms."""
    record = merchants.get(merchant_id) or {}
    for account in record.get("accounts") or []:
        if account.get("account_id") == account_id and account.get("currency"):
            return account["currency"]
    from common import terms
    return terms.currency_of(merchant_id)


def checks(line: dict, sent: dict, rail: str) -> list[str]:
    """What in a returned line does not agree with what we sent."""
    found = []
    if line["account_id"] and line["account_id"] != sent["account_id"]:
        found.append("account_differs")
    if line["amount"] != sent["amount"]:
        found.append("amount_differs")
    expected_currency = sent.get("currency") or currency_of(sent["account_id"], sent["merchant_id"])
    if line.get("currency") and line["currency"] != expected_currency:
        found.append("currency_differs")
    if sent.get("rail") and sent["rail"] != rail:
        found.append("rail_differs")
    if sent.get("sent_at") and line.get("returned_on"):
        sent_on = timeutil.parse_iso(sent["sent_at"]).date()
        returned_on = dt.date.fromisoformat(line["returned_on"])
        if returned_on < sent_on:
            found.append("returned_before_sent")
        elif rails.is_listed(rail) and returned_on > rails.returns_window_ends(rail, sent_on):
            found.append("outside_returns_window")
    return found


def row_for(line: dict, sent: dict, rail: str, source: str, kind: str) -> dict:
    code = line.get("reason") or "MS03"
    problems = checks(line, sent, rail)
    action = rails.action_for(code, rail)
    if problems:
        action = "finance_review"
    now = timeutil.now_iso()
    status = READY if action == "resend" else WAITING
    row = {
        "return_id": line["ref"], "payout_ref": sent["payout_ref"], "merchant_id": sent["merchant_id"],
        "account_id": sent["account_id"], "rail": rail, "amount": sent["amount"],
        "currency": sent.get("currency") or currency_of(sent["account_id"], sent["merchant_id"]),
        "returned_amount": line["amount"], "kind": kind, "reason": code, "meaning": rails.meaning(code), "action": action,
        "returned_on": line.get("returned_on") or now[:10], "recorded_at": now, "file": source, "line": line.get("line"),
        "checks": problems, "status": status,
        "history": [{"at": now, "by": "ll-payout-returns", "action": "recorded",
                     "detail": {"file": source, "status": status, "reason": code}}],
    }
    if sent.get("resend_of"):
        row["resend_of"] = sent["resend_of"]
    return row


def record(line: dict, rail: str, source: str, kind: str = "return") -> dict:
    """Record one returned line. Returns {ref, outcome, ...}: outcome is recorded, already_recorded
    (the same reference was recorded before, from this file or another) or unknown_reference."""
    sent = payment(line["ref"])
    if sent is None:
        return {"ref": line["ref"], "outcome": "unknown_reference"}
    row = row_for(line, sent, rail, source, kind)
    try:
        aws.client("dynamodb").put_item(TableName=RETURNS_TABLE, Item=to_item(row),
                                        ConditionExpression="attribute_not_exists(return_id)")
    except ClientError as exc:
        if aws.error_code(exc) != "ConditionalCheckFailedException":
            raise
        return {"ref": line["ref"], "outcome": "already_recorded", "return_id": line["ref"]}
    notes = annotate.payout_returned(row)
    return {"ref": line["ref"], "outcome": "recorded", "return_id": row["return_id"], "status": row["status"],
            "action": row["action"], "checks": row["checks"], "notes": notes}


# --- operator actions ------------------------------------------------------------------------------------

class Refused(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


ACTIONS = {"ready": ((WAITING,), READY), "close": ((WAITING, READY), CLOSED)}


def act(action: str, return_id: str, team: str, reason: str) -> dict:
    """Finance's decision on a return: `ready` (send it again with the merchant's next run) or `close`
    (it will not be sent again; the reason says what happened to the money instead)."""
    if action not in ACTIONS:
        raise Refused("unknown_action", f"{action!r} is not one of {', '.join(ACTIONS)}")
    if team not in rails.teams_for(action):
        raise Refused("forbidden", f"{team} may not {action} a return (contracts/payout_rails.yaml return_actions)")
    reason = (reason or "").strip()
    if not reason or len(reason) > 500:
        raise Refused("invalid_request", "a reason of 1 to 500 characters is required")
    current = get(return_id)
    if current is None:
        raise Refused("not_found", f"no return {return_id}")
    allowed, target = ACTIONS[action]
    if current.get("status") not in allowed:
        raise Refused("conflict", f"return {return_id} is {current.get('status')}; {action} needs {' or '.join(allowed)}")
    now = timeutil.now_iso()
    entry = {"at": now, "by": team, "action": action, "detail": {"reason": reason, "from": current["status"]}}
    try:
        answer = aws.client("dynamodb").update_item(
            TableName=RETURNS_TABLE, Key={"return_id": {"S": return_id}},
            UpdateExpression="SET #s = :to, #h = list_append(if_not_exists(#h, :empty), :entry), decided_by = :team, "
                             "decided_at = :now",
            ConditionExpression="#s = :from",
            ExpressionAttributeNames={"#s": "status", "#h": "history"},
            ExpressionAttributeValues=to_item({":to": target, ":from": current["status"], ":empty": [], ":entry": [entry],
                                               ":team": team, ":now": now}),
            ReturnValues="ALL_NEW")
    except ClientError as exc:
        if aws.error_code(exc) == "ConditionalCheckFailedException":
            raise Refused("conflict", f"return {return_id} changed while it was being decided; read it again") from None
        raise
    return from_item(answer["Attributes"])

