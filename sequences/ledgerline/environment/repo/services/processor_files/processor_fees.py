"""The processor's fee report (`fees/<day>.csv`, docs/runbooks/processor-files.md).

Per charge, what the processor kept (interchange, scheme fee, its processing fee, total), as decimal
amounts in the charge's currency. Each line is matched to its capture and kept in `processor_fees`:
matched, charge_missing, currency_differs (the capture is in another currency) or lines_differ (the
parts do not add up to the total). A matched line has our fee (the capture's `fee`) and the margin;
a negative margin is counted in the summary (per merchant and currency), not raised.
"""

from __future__ import annotations

from common import money, timeutil
from common.ledger_write import to_item

import processor_exceptions
import processor_formats
import processor_ledger
import processor_store

PREFIX = "fees/"
PARTS = ("interchange", "scheme_fee", "processing_fee")
EXCEPTION_OF = {"charge_missing": "fee_charge_missing", "currency_differs": "fee_currency_differs",
                "lines_differ": "fee_lines_differ"}


def amounts(row: dict) -> dict[str, int]:
    """The line's amounts in minor units of its currency."""
    return {name: money.parse_major(row[name]) for name in PARTS + ("total_fee",)}


def check(row: dict) -> dict:
    """One line against the ledger: the line as kept in `processor_fees`."""
    charge = row["charge_id"]
    capture = processor_ledger.capture_for_charge(charge)
    found = amounts(row)
    out = {"charge_id": charge, "currency": row["currency"], **found, "line": row["line"]}
    if capture is None:
        return dict(out, status="charge_missing")
    out.update(merchant_id=capture["merchant_id"], account_id=capture["account_id"], txn_ref=capture["txn_ref"],
               captured=int(capture["amount"]), captured_at=capture.get("posted_at"))
    currency = processor_ledger.capture_currency(capture)
    if currency != row["currency"]:
        return dict(out, status="currency_differs", capture_currency=currency)
    parts = found["interchange"] + found["scheme_fee"] + found["processing_fee"]
    our_fee = int(capture.get("fee") or 0)
    out.update(our_fee=our_fee, margin=our_fee - found["total_fee"])
    if parts != found["total_fee"]:
        return dict(out, status="lines_differ", parts=parts)
    return dict(out, status="matched")


def reconcile(key: str, body: str, day: str) -> dict:
    """Check every line of one fee report; keep the lines, the exceptions and the day's summary."""
    from common import aws
    rows, problems = processor_formats.read(PREFIX, body)
    ddb = aws.client("dynamodb")
    counts = {status: 0 for status in ("matched", "charge_missing", "currency_differs", "lines_differ")}
    summary: dict = {}
    exceptions: dict[str, int] = {}
    now = timeutil.now_iso()
    for row in rows:
        try:
            line = check(row)
        except (ValueError, ArithmeticError) as exc:
            problems.append({"line": row["line"], "problem": f"amount cannot be read in {row['currency']}: {exc}",
                             "ref": row["charge_id"]})
            continue
        counts[line["status"]] += 1
        ddb.put_item(TableName=processor_ledger.FEES_TABLE, Item=to_item(dict(line, file=key, day=day, checked_at=now)))
        if line["status"] == "matched":
            processor_store.add_up(summary, line["merchant_id"], line["currency"], {
                "charges": 1, "our_fee": line["our_fee"], "processor_fee": line["total_fee"], "margin": line["margin"],
                "interchange": line["interchange"], "scheme_fee": line["scheme_fee"],
                "processing_fee": line["processing_fee"], "below_cost": 1 if line["margin"] < 0 else 0})
        facts = {k: line.get(k) for k in ("merchant_id", "account_id", "txn_ref", "currency", "capture_currency",
                                         "total_fee", "parts") if line.get(k) is not None}
        for status, kind in EXCEPTION_OF.items():
            outcome = processor_exceptions.observe(kind, line["charge_id"], line["status"] == status, facts, key, day)
            if outcome:
                exceptions[outcome] = exceptions.get(outcome, 0) + 1
    return {"rows": len(rows), "counts": counts, "problems": problems, "summary": summary, "exceptions": exceptions}


def lines(day: str | None = None, merchant_id: str | None = None, status: str | None = None) -> list[dict]:
    rows = processor_ledger.scan(processor_ledger.FEES_TABLE)
    if day:
        rows = [r for r in rows if r.get("day") == day]
    if merchant_id:
        rows = [r for r in rows if r.get("merchant_id") == merchant_id]
    if status:
        rows = [r for r in rows if r.get("status") == status]
    return sorted(rows, key=lambda r: (r.get("day", ""), r.get("line", 0), r["charge_id"]))
