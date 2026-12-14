"""The processor's dispute report (`disputes/<day>.csv`, docs/runbooks/processor-chargebacks.md).

Each line is matched to its capture (common/processor.py), then to the capture's dispute postings
(processor_ledger.py), and what the ledger holds for it now is compared with the processor's status:

    open         holds the disputed amount: held; another amount: hold_differs; nothing: not_held
    won, lost    held, then released (won) or given up (lost), holds nothing now: released,
                 lost_posted; still holds something: decision_not_posted; never held: not_held
    closed       holds nothing: closed; something: decision_not_posted
    any          no capture: charge_missing; another currency than the capture: currency_differs

Lines are kept in `processor_disputes` by dispute id. Totals are per currency: disputed and open,
held for the open ones, held in all. Every status but held, released, lost_posted and closed opens
an exception, and a later report that finds the dispute in order clears it.
"""

from __future__ import annotations

from common import money, timeutil
from common.ledger_write import to_item

import processor_exceptions
import processor_formats
import processor_ledger
import processor_store

PREFIX = "disputes/"
EXCEPTION_OF = {"charge_missing": "dispute_charge_missing", "currency_differs": "dispute_currency_differs",
                "not_held": "dispute_not_held", "hold_differs": "dispute_hold_differs",
                "decision_not_posted": "dispute_decision_not_posted"}
IN_ORDER = ("held", "released", "lost_posted", "closed")


def status_of(outcome: str, disputed: int, postings: list[dict]) -> str:
    held = processor_ledger.held_now(postings)
    stages = {p["stage"] for p in postings}
    if outcome == "open":
        if held == disputed:
            return "held"
        return "hold_differs" if held else "not_held"
    if outcome == "closed":
        return "decision_not_posted" if held else "closed"
    if not postings:
        return "not_held"
    if held:
        return "decision_not_posted"
    wanted = processor_ledger.RELEASE if outcome == "won" else processor_ledger.LOSS
    return ("released" if outcome == "won" else "lost_posted") if wanted in stages else "decision_not_posted"


def check(row: dict) -> dict:
    disputed = money.parse_major(row["amount"])
    outcome = processor_formats.dispute_outcome(row["status"])
    out = {"dispute_id": row["dispute_id"], "charge_id": row["charge_id"], "amount": disputed, "currency": row["currency"],
           "reason": row.get("reason", ""), "processor_status": row["status"], "outcome": outcome,
           "opened_on": row["opened_on"], "decided_on": row.get("decided_on") or None, "line": row["line"]}
    capture = processor_ledger.capture_for_charge(row["charge_id"])
    if capture is None:
        return dict(out, status="charge_missing", held=0, postings=[])
    out.update(merchant_id=capture["merchant_id"], account_id=capture["account_id"], capture_ref=capture["txn_ref"],
               captured=int(capture["amount"]))
    currency = processor_ledger.capture_currency(capture)
    if currency != row["currency"]:
        return dict(out, status="currency_differs", capture_currency=currency, held=0, postings=[])
    postings = processor_ledger.dispute_postings(capture, row["dispute_id"])
    out["postings"] = [{"txn_ref": p["txn_ref"], "stage": p["stage"], "amount": int(p.get("amount") or 0),
                        "posted_at": p.get("posted_at")} for p in postings]
    out["held"] = processor_ledger.held_now(postings)
    out["status"] = status_of(outcome, disputed, postings)
    return out


def reconcile(key: str, body: str, day: str) -> dict:
    from common import aws
    rows, problems = processor_formats.read(PREFIX, body)
    ddb = aws.client("dynamodb")
    counts: dict[str, int] = {}
    totals: dict[str, dict[str, int]] = {}
    summary: dict = {}
    exceptions: dict[str, int] = {}
    now = timeutil.now_iso()
    holds_supported = bool(processor_ledger.dispute_stages())
    for row in rows:
        try:
            line = check(row)
        except (ValueError, ArithmeticError) as exc:
            problems.append({"line": row["line"], "problem": f"amount cannot be read in {row['currency']}: {exc}",
                             "ref": row["dispute_id"]})
            continue
        counts[line["status"]] = counts.get(line["status"], 0) + 1
        ddb.put_item(TableName=processor_ledger.DISPUTES_TABLE, Item=to_item(dict(line, file=key, day=day, checked_at=now)))
        bucket = totals.setdefault(line["currency"], {"disputed_open": 0, "held_for_open": 0, "held": 0, "disputes": 0})
        bucket["disputes"] += 1
        bucket["held"] += line["held"]
        if line["outcome"] == "open":
            bucket["disputed_open"] += line["amount"]
            bucket["held_for_open"] += line["held"]
        processor_store.add_up(summary, line.get("merchant_id", ""), line["currency"], {
            "disputes": 1, "open": 1 if line["outcome"] == "open" else 0, "disputed": line["amount"], "held": line["held"]})
        facts = {k: line.get(k) for k in ("merchant_id", "account_id", "capture_ref", "charge_id", "currency",
                                         "capture_currency", "amount", "held", "processor_status") if line.get(k) is not None}
        for status, kind in EXCEPTION_OF.items():
            outcome = processor_exceptions.observe(kind, line["dispute_id"], line["status"] == status, facts, key, day)
            if outcome:
                exceptions[outcome] = exceptions.get(outcome, 0) + 1
    return {"rows": len(rows), "counts": dict(sorted(counts.items())), "problems": problems, "summary": summary,
            "totals": dict(sorted(totals.items())), "exceptions": exceptions, "holds_supported": holds_supported}


def disputes(day: str | None = None, merchant_id: str | None = None, status: str | None = None) -> list[dict]:
    rows = processor_ledger.reported_disputes(merchant_id)
    if day:
        rows = [r for r in rows if r.get("day") == day]
    if status:
        rows = [r for r in rows if r.get("status") == status]
    return rows


def recheck(dispute_id: str) -> dict | None:
    """One kept dispute checked against the ledger as it is now (nothing is written)."""
    from common import aws
    from common.ledger_write import from_item
    item = aws.client("dynamodb").get_item(TableName=processor_ledger.DISPUTES_TABLE,
                                          Key={"dispute_id": {"S": dispute_id}}).get("Item")
    if not item:
        return None
    kept = from_item(item)
    row = {"dispute_id": kept["dispute_id"], "charge_id": kept["charge_id"], "amount": money.format_minor(int(kept["amount"])),
           "currency": kept["currency"], "reason": kept.get("reason", ""), "status": kept["processor_status"],
           "opened_on": kept["opened_on"], "decided_on": kept.get("decided_on") or "", "line": kept.get("line", 0)}
    return {"kept": kept, "now": check(row)}
