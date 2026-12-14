"""Payout reconciliation: what each rail says it did with each line of our payment files
(docs/runbooks/payouts-reconciliation.md, which lists the statuses).

For every payment reference a rail acknowledges, `payout_recon` keeps one row (key `ref`). An
acknowledgement is compared with our own payment file for the same run and rail
(s3://ll-payout-files/runs/<run id>/<payment file>), read back as the rail received it, and each
reference with what the ledger posted for it (the payout's transaction) or with the return it sent
again (`rsd_...`). Lines of our file the acknowledgement leaves out are `not_acknowledged`; a rejected
line is also recorded as a return. A row that says `returned` keeps saying it: an acknowledgement
that arrives after the return does not undo it.
"""

from __future__ import annotations

import inbound
import returns
from botocore.exceptions import ClientError
from common import aws, settings, timeutil
from common.ledger_write import from_item, to_item
from services.payouts import rails

RECON_TABLE = "payout_recon"
EXCEPTIONS = ("rejected", "amount_differs", "account_differs", "currency_differs", "unknown_reference", "not_acknowledged")
STATUSES = ("accepted", "returned") + EXCEPTIONS


def get(ref: str) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=RECON_TABLE, Key={"ref": {"S": ref}}, ConsistentRead=True).get("Item")
    return from_item(item) if item else None


def all_rows() -> list[dict]:
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": RECON_TABLE}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: (row.get("checked_at", ""), row["ref"]))


def put(row: dict) -> bool:
    """Write a recon row unless the reference is already `returned`. True when written."""
    try:
        aws.client("dynamodb").put_item(TableName=RECON_TABLE, Item=to_item(row),
                                        ConditionExpression="attribute_not_exists(#s) OR #s <> :returned",
                                        ExpressionAttributeNames={"#s": "status"},
                                        ExpressionAttributeValues={":returned": {"S": "returned"}})
        return True
    except ClientError as exc:
        if aws.error_code(exc) == "ConditionalCheckFailedException":
            return False
        raise


def mark_returned(ref: str, return_id: str, source: str) -> None:
    """The rail returned the payment: its recon row says so, whatever it said before."""
    current = get(ref) or {"ref": ref}
    current.update(status="returned", return_id=return_id, returned_in=source, checked_at=timeutil.now_iso())
    aws.client("dynamodb").put_item(TableName=RECON_TABLE, Item=to_item(current))


def our_file(run_id: str, rail: str) -> inbound.Inbound | None:
    """Our payment file of the run for the rail, read back; None when the run wrote none."""
    key = rails.payment_file_key(run_id, rail)
    try:
        body = aws.client("s3").get_object(Bucket=settings.PAYOUT_FILES_BUCKET, Key=key)["Body"].read().decode()
    except ClientError as exc:
        if aws.error_code(exc) in ("NoSuchKey", "404", "NotFound"):
            return None
        raise
    return inbound.parse_payment_file(rails.payment_file(rail), body)


def received_on(received_at: str | None, default: str) -> str:
    """The day of an acknowledgement's receipt time: the bank writes YYYYMMDDHHMM, the wallet ISO 8601."""
    text = (received_at or "").strip() or default
    if text[:8].isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    return text[:10]


def compare(line: dict, sent: dict | None, rail: str) -> str:
    """The status of one acknowledged line."""
    if sent is None:
        return "unknown_reference"
    if line["status"] == "rejected":
        return "rejected"
    if line["account_id"] and line["account_id"] != sent["account_id"]:
        return "account_differs"
    if line["amount"] != sent["amount"]:
        return "amount_differs"
    expected = sent.get("currency") or returns.currency_of(sent["account_id"], sent["merchant_id"])
    if line.get("currency") and line["currency"] != expected:
        return "currency_differs"
    return "accepted"


def acknowledgement(found: inbound.Inbound) -> dict:
    """Reconcile one acknowledgement file. Returns counts per status and the references by status."""
    rail, run_id, source = found.rail, found.header.get("run_id", ""), found.key
    now = timeutil.now_iso()
    counts = {status: 0 for status in STATUSES}
    listed = set()
    by_status: dict[str, list[str]] = {}
    recorded_returns = []
    for line in found.lines:
        listed.add(line["ref"])
        sent = returns.payment(line["ref"])
        status = compare(line, sent, rail)
        row = {"ref": line["ref"], "status": status, "rail": rail, "run_id": run_id, "file": source, "line": line["line"],
               "checked_at": now, "acknowledged_amount": line["amount"], "acknowledged_account": line["account_id"],
               "acknowledged_currency": line.get("currency") or ""}
        if sent:
            row.update(payout_ref=sent["payout_ref"], merchant_id=sent["merchant_id"], account_id=sent["account_id"],
                       amount=sent["amount"])
        if line.get("reason"):
            row["reason"] = line["reason"]
        if not put(row):
            status = "returned"
        counts[status] += 1
        by_status.setdefault(status, []).append(line["ref"])
        if status == "rejected":
            outcome = returns.record(dict(line, returned_on=received_on(found.header.get("received_at"), now)), rail,
                                     source, kind="rejection")
            recorded_returns.append(outcome)
    ours = our_file(run_id, rail) if run_id else None
    if ours is not None:
        for line in ours.lines:
            if line["ref"] in listed:
                continue
            sent = returns.payment(line["ref"])
            row = {"ref": line["ref"], "status": "not_acknowledged", "rail": rail, "run_id": run_id, "file": source,
                   "checked_at": now, "amount": line["amount"], "account_id": line["account_id"]}
            if sent:
                row.update(payout_ref=sent["payout_ref"], merchant_id=sent["merchant_id"])
            if put(row):
                counts["not_acknowledged"] += 1
                by_status.setdefault("not_acknowledged", []).append(line["ref"])
    return {"run_id": run_id, "our_file": ours is not None, "counts": {k: v for k, v in counts.items() if v},
            "exceptions": {k: v for k, v in by_status.items() if k in EXCEPTIONS}, "returns": recorded_returns}


def overdue(rows: list[dict], payouts: list[dict], as_of) -> list[dict]:
    """Payouts the rail should have acknowledged by `as_of` and has not: `payouts` are payout
    transactions ({txn_ref, merchant_id, account_id, amount, rail, posted_at}), `rows` the recon rows."""
    acknowledged = {row["ref"] for row in rows if row.get("status") != "not_acknowledged"}
    found = []
    for txn in payouts:
        rail = txn.get("rail") or rails.default_rail()
        if txn["txn_ref"] in acknowledged or not rails.is_listed(rail):
            continue
        due = rails.acknowledgement_due(rail, timeutil.parse_iso(txn["posted_at"]))
        if due < as_of:
            found.append({"txn_ref": txn["txn_ref"], "merchant_id": txn["merchant_id"], "account_id": txn["account_id"],
                          "amount": int(txn["amount"]), "rail": rail, "posted_at": txn["posted_at"], "due": due.isoformat(),
                          "run_id": txn.get("run_id", "")})
    return found
