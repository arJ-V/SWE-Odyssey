"""ll-processor-files: matches the processor's daily files to our captures.

The processor drops a CSV report per day into s3://ll-processor-inbound/reports/<day>.csv
(columns charge_id, amount, currency, captured_at). Each row is matched to its capture by the
charge id (common/processor.py) and recorded in `processor_recon`: matched, missing (no capture
in the ledger) or amount_differs. Its fee reports (`fees/`, processor_fees.py) and dispute reports
(`disputes/`, processor_chargebacks.py) arrive the same way (formats: processor_formats.py). Every
file is logged (processor_store.py) and read once per body; every failed check opens an exception
that a later file clears (processor_exceptions.py). Direct invocations: {"reprocess": KEY} and
{"exception": {"action", "exception_id", "team", "reason", "assignee"}}.
"""

from __future__ import annotations

import csv
import io
import logging
import urllib.parse

from common import aws, metrics, processor, settings, timeutil
from common.ledger_write import to_item

import processor_chargebacks
import processor_exceptions
import processor_fees
import processor_formats
import processor_store

log = logging.getLogger()
log.setLevel(logging.INFO)

RECON_EXCEPTIONS = {"missing": "charge_missing", "amount_differs": "amount_differs"}


def reconcile_report(body: str, source: str, day: str | None = None) -> dict:
    ddb = aws.client("dynamodb")
    counts = {"matched": 0, "missing": 0, "amount_differs": 0}
    if body.startswith("\ufeff"):          # a byte-order mark, as processor_formats.read() reads it
        body = body[1:]
    for row in csv.DictReader(io.StringIO(body)):
        charge = row.get("charge_id", "").strip()
        if not charge:
            continue
        capture = processor.capture_for_charge(charge)
        amount = int(row["amount"])
        if capture is None:
            status = "missing"
        elif int(capture["amount"]) != amount:
            status = "amount_differs"
        else:
            status = "matched"
        counts[status] += 1
        ddb.put_item(TableName=settings.PROCESSOR_RECON_TABLE, Item=to_item({
            "charge_id": charge, "status": status, "report": source, "amount": amount,
            "currency": row.get("currency", "USD").upper(), "txn_ref": (capture or {}).get("txn_ref", ""),
            "checked_at": timeutil.now_iso()}))
        if day:
            facts = {"amount": amount, "currency": row.get("currency", "USD").upper()}
            if capture is not None:
                facts.update(merchant_id=capture["merchant_id"], account_id=capture["account_id"],
                             txn_ref=capture["txn_ref"], captured=int(capture["amount"]))
            for recon_status, kind in RECON_EXCEPTIONS.items():
                processor_exceptions.observe(kind, charge, status == recon_status, facts, source, day)
    return counts


def process(key: str, body: str, *, again: bool = False) -> dict:
    """One processor file, by its key's prefix. Logged in `processor_files`."""
    try:
        prefix, day = processor_formats.kind_of(key)
    except processor_formats.FileRefused as refused:
        log.warning("not a processor file: %s", key)
        return {"file": key, "error": refused.code, "detail": refused.detail}
    kind = processor_formats.KINDS[prefix]["kind"]
    if not again and processor_store.seen(key, body):
        return {"file": key, "kind": kind, "already_processed": True}
    try:
        if prefix == "reports/":
            processor_formats.read(prefix, body)
            counts = reconcile_report(body, key, day)
            result = {"rows": sum(counts.values()), "counts": counts, "problems": [], "summary": None}
        elif prefix == "fees/":
            result = processor_fees.reconcile(key, body, day)
        else:
            result = processor_chargebacks.reconcile(key, body, day)
    except processor_formats.FileRefused as refused:
        processor_store.record(key, kind, day, body, status="refused", rows=0, counts={}, problems=[],
                               detail=f"{refused.code}: {refused.detail}")
        log.warning("%s refused: %s", key, refused)
        metrics.emit("ll-processor-files", {"ProcessorFilesRead": 0, "ProcessorFilesRefused": 1}, Kind=kind)
        return {"file": key, "kind": kind, "error": refused.code, "detail": refused.detail}
    processor_store.record(key, kind, day, body, status="processed", rows=result["rows"], counts=result["counts"],
                           problems=result["problems"], summary=result.get("summary"))
    answer = {"file": key, "report": key, "kind": kind, "day": day, "rows": result["rows"], "counts": result["counts"],
              "problems": len(result["problems"]), "exceptions": result.get("exceptions", {})}
    if "totals" in result:
        answer.update(totals=result["totals"], holds_supported=result["holds_supported"])
    log.info("%s: %s", key, answer)
    opened = answer["exceptions"]
    metrics.emit("ll-processor-files", {"ProcessorFilesRead": 1, "ProcessorFilesRefused": 0,
                                        "ProcessorRowProblems": answer["problems"],
                                        "ProcessorExceptionsOpened": opened.get("opened", 0) + opened.get("reopened", 0)},
                 Kind=kind)
    return answer


def exception_action(request: dict) -> dict:
    if not isinstance(request, dict):
        return {"error": "invalid_request", "detail": "exception takes {action, exception_id, team, reason}"}
    try:
        row = processor_exceptions.act(request.get("exception_id", ""), request.get("action", ""), request.get("team", ""),
                                       request.get("reason", ""), request.get("assignee"))
    except processor_exceptions.Refused as refused:
        return {"error": refused.code, "detail": refused.detail}
    return {"exception": row}


def lambda_handler(event, context):
    event = event or {}
    if "exception" in event:
        return exception_action(event["exception"])
    if "reprocess" in event:
        key = str(event["reprocess"])
        try:
            body = processor_store.body_of(key)
        except Exception as exc:          # the object is not there: say so, do not fail the invocation
            return {"file": key, "error": "not_found", "detail": str(exc)}
        return process(key, body, again=True)
    results = []
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
        body = aws.client("s3").get_object(Bucket=bucket, Key=key)["Body"].read().decode()
        results.append(process(key, body))
    return {"reports": results}
