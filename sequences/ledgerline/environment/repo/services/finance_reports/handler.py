"""ll-finance-reports: finance's daily reports and period close (docs/runbooks/finance-reports.md).

Started by the nightly rule ll-finance-reports-nightly (02:30 UTC, after the GL export's nightly
run and settlement) for yesterday, and directly by `ledgerctl finance`:

    {} or {"day": "2027-04-13"}                          every daily report of the day, kept in S3
    {"report": "trial_balance" | "merchant_balances" | "settlement" | "gl_compare",
     "day": "2027-04-13", "merchant": "mer-example"}      one report (merchant: balances, settlement)
    {"period": "2027-04", "action": "close" | "reopen" | "check", "team": "finance-ops",
     "reason": "..."}                                     period close (periods.py)

Every report reads the ledger as it is when the run starts (ledger_view.py) and writes nothing but
its own files and `finance_periods`. A report that refuses (a type without a GL mapping) answers
{"error", "detail", "problems"} and keeps no file. The day's other reports are still made.
"""

from __future__ import annotations

import datetime as dt
import logging
import re

from common import metrics, timeutil

import gl_compare
import ledger_view
import merchant_balances
import periods
import report_files
import settlement_report
import trial_balance

log = logging.getLogger()
log.setLevel(logging.INFO)

_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REPORTS = ("trial_balance", "merchant_balances", "settlement", "gl_compare")
MERCHANT_REPORTS = ("merchant_balances", "settlement")
PERIOD_ACTIONS = ("close", "reopen", "check")


def _day(event: dict) -> str:
    day = event.get("day") or (timeutil.utc_today() - dt.timedelta(days=1)).isoformat()
    if not isinstance(day, str) or not _DAY.match(day):
        raise ValueError(f"{day!r} is not a day (YYYY-MM-DD)")
    dt.date.fromisoformat(day)
    return day


def make(name: str, day: str, view, merchant: str | None = None) -> tuple[dict, dict]:
    """Build one report: (the report, its tables for report_files.store)."""
    if name == "trial_balance":
        report = trial_balance.build(day, view)
        return report, trial_balance.tables(report)
    if name == "merchant_balances":
        report = merchant_balances.build(day, view, merchant)
        return report, merchant_balances.tables(report)
    if name == "settlement":
        report = settlement_report.build(day, view, merchant)
        return report, settlement_report.tables(report)
    report = gl_compare.build(day, view)
    return report, gl_compare.tables(report)


def summary(name: str, report: dict) -> dict:
    if name == "trial_balance":
        return {"status": report["status"], "transactions": report["transactions"], "lines": report["lines"],
                "totals": report["totals"]}
    if name == "merchant_balances":
        return {"accounts": len(report["rows"]), "platform_accounts": len(report["platform"]), "totals": report["totals"]}
    if name == "settlement":
        return {"statuses": report["statuses"], "problems": len(report["problems"]), "totals": report["totals"],
                "settled_types": report["settled_types"]}
    return {"agrees": report["agrees"], "counts": report["counts"], "ledger_lines": report["ledger_lines"],
            "gl_lines": report["gl_lines"]}


def run_one(name: str, day: str, view, merchant: str | None = None, *, keep: bool = True) -> dict:
    if name not in MERCHANT_REPORTS:
        merchant = None
    try:
        report, tables = make(name, day, view, merchant)
    except trial_balance.Refused as refused:
        log.warning("%s %s refused: %s", name, day, refused)
        return {"report": name, "day": day, "error": refused.code, "detail": refused.detail,
                "problems": refused.problems}
    folder = day if merchant is None else f"{day}/{merchant}"
    keys = report_files.store(folder, name, report, tables) if keep else []
    return dict({"report": name, "day": day, "keys": keys}, **summary(name, report))


def run_day(day: str) -> dict:
    view = ledger_view.LedgerView()
    view.load_days(day, day)
    answers = [run_one(name, day, view) for name in REPORTS]
    failed = [answer["report"] for answer in answers if answer.get("error")]
    log.info("finance reports of %s: %s", day, {a["report"]: a.get("error") or "kept" for a in answers})
    for answer in answers:
        metrics.emit("ll-finance-reports", {"ReportsKept": 0 if answer.get("error") else 1,
                                            "ReportsRefused": 1 if answer.get("error") else 0}, Kind=answer["report"])
    return {"day": day, "reports": answers, "failed": failed}


def run_period(event: dict) -> dict:
    period, action = event.get("period"), event.get("action")
    try:
        if action == "close":
            row = periods.close(period, event.get("team", ""), ledger_view.LedgerView())
            return {"period": row}
        if action == "reopen":
            return {"period": periods.reopen(period, event.get("team", ""), event.get("reason", ""))}
        return {"check": periods.check(period, ledger_view.LedgerView())}
    except periods.Refused as refused:
        log.warning("period %s %s refused: %s", period, action, refused)
        return dict({"error": refused.code, "detail": refused.detail}, **refused.extra)


def lambda_handler(event, context):
    event = event or {}
    try:
        if event.get("period") is not None:
            if event.get("action") not in PERIOD_ACTIONS:
                return {"error": "invalid_request", "detail": f"action must be one of {', '.join(PERIOD_ACTIONS)}"}
            return run_period(event)
        day = _day(event)
        if event.get("report"):
            if event["report"] not in REPORTS:
                return {"error": "invalid_request", "detail": f"report must be one of {', '.join(REPORTS)}"}
            return run_one(event["report"], day, ledger_view.LedgerView(), event.get("merchant"),
                           keep=event.get("keep", True))
        return run_day(day)
    except ValueError as exc:
        return {"error": "invalid_request", "detail": str(exc)}
