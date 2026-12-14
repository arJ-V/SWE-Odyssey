"""ll-payout-returns: what the payout rails send back (docs/runbooks/payouts-returns.md,
payouts-reconciliation.md, payouts-bank-files.md).

Started by S3 for every object the rails deliver to s3://ll-bank-inbound/, and directly by
`ledgerctl payout-returns` and `ledgerctl payout-bank`:

    {"Records": [...]}                                            S3 notifications: read each file
    {"action": "reprocess", "key": "bank/returns/20260414-1.txt"} read a delivered file again
    {"action": "ready" | "close", "return_id": "...", "team": "finance-ops", "reason": "..."}

An acknowledgement (`<prefix>acks/`) is reconciled against our payment file and the ledger
(recon.py); a returns file (`<prefix>returns/`) records each returned payout (returns.py). Reading a
file twice changes nothing: rows are keyed by payment reference and written once, and the notes on
the ledger go through the maintenance path under fixed identities. What was made of each file is kept
as s3://ll-payout-files/bank-files/<key>.json, which `ledgerctl payout-bank files` lists.
"""

from __future__ import annotations

import json
import logging
import urllib.parse

import inbound
import recon
import returns
from common import aws, metrics, settings, timeutil
from services.payouts import rails

log = logging.getLogger()
log.setLevel(logging.INFO)

def report_key(key: str) -> str:
    return f"{inbound.REPORT_PREFIX}{key}.json"


def _store_report(report: dict) -> None:
    aws.client("s3").put_object(Bucket=settings.PAYOUT_FILES_BUCKET, Key=report_key(report["key"]),
                                Body=json.dumps(report, indent=1, sort_keys=True, default=str).encode(),
                                ContentType="application/json")


def read_file(key: str, text: str) -> dict:
    """Parse and act on one delivered file; the report of what was made of it."""
    rail = rails.inbound_rail(key)
    prefix = rails.rail(rail)["inbound_prefix"] if rail else None
    found = inbound.parse(key, text, rail, prefix)
    report = {"key": key, "rail": rail, "kind": found.kind, "read_at": timeutil.now_iso(), "header": found.header,
              "lines": len(found.lines), "problems": found.problems, "used": found.usable}
    if not found.usable:
        log.warning("inbound file %s not used: %s", key, found.problems)
        return report
    if found.kind == "acks":
        report["acknowledgement"] = recon.acknowledgement(found)
    else:
        outcomes = []
        for line in found.lines:
            outcome = returns.record(line, rail, key)
            if outcome["outcome"] in ("recorded", "already_recorded"):
                recon.mark_returned(line["ref"], outcome["return_id"], key)
            else:
                recon.put({"ref": line["ref"], "status": "unknown_reference", "rail": rail, "file": key,
                           "line": line["line"], "checked_at": timeutil.now_iso(), "acknowledged_amount": line["amount"],
                           "acknowledged_account": line["account_id"], "reason": line["reason"]})
            outcomes.append(outcome)
        counts: dict[str, int] = {}
        for outcome in outcomes:
            counts[outcome["outcome"]] = counts.get(outcome["outcome"], 0) + 1
        report["returns"] = {"counts": counts, "lines": outcomes}
    return report


def read_object(bucket: str, key: str) -> dict:
    body = aws.client("s3").get_object(Bucket=bucket, Key=key)["Body"].read()
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        report = {"key": key, "rail": rails.inbound_rail(key), "kind": None, "read_at": timeutil.now_iso(), "lines": 0,
                  "problems": [{"line": None, "problem": "the file is not UTF-8 text"}], "used": False}
    else:
        report = read_file(key, text)
    _store_report(report)
    log.info("inbound file %s: %s", key, json.dumps({k: report.get(k) for k in ("kind", "rail", "lines", "used")}))
    metrics.emit("ll-payout-returns", {"BankFilesRead": 1, "BankFilesUnused": 0 if report.get("used") else 1},
                 Kind=report.get("kind") or "unknown", Rail=report.get("rail") or "unknown")
    return report


def lambda_handler(event, context):
    event = event or {}
    if "Records" in event:
        reports = []
        for record in event["Records"]:
            bucket = record["s3"]["bucket"]["name"]
            key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
            reports.append(read_object(bucket, key))
        return {"files": [{k: r.get(k) for k in ("key", "kind", "rail", "lines", "used")} for r in reports]}
    action = event.get("action")
    if action == "reprocess":
        return read_object(event.get("bucket") or inbound.INBOUND_BUCKET, event["key"])
    if action in returns.ACTIONS:
        try:
            row = returns.act(action, event.get("return_id", ""), event.get("team", ""), event.get("reason", ""))
        except returns.Refused as refused:
            return {"error": refused.code, "detail": refused.detail}
        return {"return": row}
    return {"error": "invalid_request", "detail": f"unknown event: {sorted(event)}"}
