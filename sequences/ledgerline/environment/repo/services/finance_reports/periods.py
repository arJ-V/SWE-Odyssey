"""Period close (docs/runbooks/finance-period-close.md): finance closes each month once its books agree.

A period is a calendar month (`2027-04`). Closing it checks every day of the month:

- the trial balance runs (every type mapped, every transaction readable) and balances;
- the ledger and the GL journal agree line by line (gl_compare.py);
- the settlement report has nothing finance must look at (no `differs`, no `due`, no problem).

When every day passes, the close keeps the month's trial balance (the sum of its days') and the
merchant balances at the end of its last day under
s3://ll-finance-exports/reports/close/<period>/, and records the period in `finance_periods`: who
closed it, when, and a digest of every journal line the ledger books for the month. When a day
fails, nothing is kept but the attempt (`last_attempt`, with the problems), and the period stays open.

`check` books the month again and compares: a closed period whose digest changed, or whose GL
journal no longer agrees, has had something booked into it after the close. Only finance-ops
closes and reopens a period; a reopen needs a reason, and the period is closed again the same way.
"""

from __future__ import annotations

import re

from botocore.exceptions import ClientError

from common import aws, journal, timeutil
from common.ledger_write import from_item, to_item

import gl_compare
import merchant_balances
import report_files
import settlement_report
import trial_balance

TABLE = "finance_periods"
CLOSERS = ("finance-ops",)
_PERIOD = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
MAX_LISTED = 20


class Refused(RuntimeError):
    def __init__(self, code: str, detail: str, **extra):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.extra = code, detail, extra


def get(period: str) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=TABLE, Key={"period": {"S": period}}, ConsistentRead=True).get("Item")
    return from_item(item) if item else None


def all_periods() -> list[dict]:
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": TABLE}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: row["period"])


def _valid(period: str) -> None:
    if not isinstance(period, str) or not _PERIOD.match(period):
        raise Refused("invalid_period", f"{period!r} is not a month (YYYY-MM)")


def _may(team: str) -> None:
    if team not in CLOSERS:
        raise Refused("forbidden", f"{team or 'nobody'} may not close or reopen a period ({', '.join(CLOSERS)} may)")


def _ended(period: str) -> None:
    last = journal.period_days(period)[-1]
    if last >= timeutil.utc_today().isoformat():
        raise Refused("period_not_ended", f"{period} ends on {last}; it can be closed from the day after")


def review(period: str, view) -> dict:
    """Every check of every day of the period: {days: [...], problems: [...], reports: [...], lines: [...]}."""
    days = journal.period_days(period)
    view.load_days(days[0], days[-1])
    problems, reports, lines = [], [], []
    for day in days:
        try:
            report = trial_balance.build(day, view)
        except trial_balance.Refused as refused:
            problems.append({"day": day, "check": "trial_balance", "problem": refused.code, "detail": refused.detail})
            continue
        if report["status"] != trial_balance.STATUS_BALANCED:
            problems.append({"day": day, "check": "trial_balance", "problem": "unbalanced",
                             "detail": report["out_of_balance"]})
        reports.append(report)
        compared = gl_compare.build(day, view)
        if not compared["agrees"]:
            problems.append({"day": day, "check": "gl_journal", "problem": "differs",
                             "detail": {name: count for name, count in compared["counts"].items() if count}})
        settled = settlement_report.build(day, view, with_entries=False)
        if not settlement_report.clean(settled):
            problems.append({"day": day, "check": "settlement", "problem": "needs_review",
                             "detail": {"statuses": settled["statuses"], "problems": len(settled["problems"])}})
        booked, _ = journal.lines_of_all(view.transactions_on(day))
        lines += booked
    return {"days": days, "problems": problems, "reports": reports, "lines": lines}


def close(period: str, team: str, view) -> dict:
    _valid(period)
    _may(team)
    _ended(period)
    row = get(period)
    if row and row.get("status") == "closed":
        raise Refused("already_closed", f"{period} was closed by {row.get('closed_by')} at {row.get('closed_at')}")
    before = journal.previous_period(period)
    earlier = get(before)
    if earlier and earlier.get("status") != "closed":
        raise Refused("previous_period_open", f"{before} was reopened; close it again first")

    found = review(period, view)
    now = timeutil.now_iso()
    history = list((row or {}).get("history") or [])
    if found["problems"]:
        attempt = {"at": now, "team": team, "problems": found["problems"][:MAX_LISTED],
                   "problem_count": len(found["problems"])}
        _put(dict(row or {"period": period, "status": "open"}, last_attempt=attempt, history=history))
        raise Refused("checks_failed", f"{len(found['problems'])} check(s) failed in {period}",
                      problems=found["problems"][:MAX_LISTED])

    month = trial_balance.combine(period, found["reports"])
    folder = f"close/{period}"
    keys = report_files.store(folder, "trial_balance", month, trial_balance.tables(month))
    balances = merchant_balances.build(found["days"][-1], view)
    keys += report_files.store(folder, "merchant_balances", balances, merchant_balances.tables(balances))
    history.append({"action": "close", "team": team, "at": now})
    closed = {"period": period, "status": "closed", "closed_by": team, "closed_at": now,
              "digest": journal.digest(found["lines"]), "lines": len(found["lines"]),
              "transactions": month["transactions"], "totals": month["totals"], "reports": keys,
              "history": history}
    try:
        aws.client("dynamodb").put_item(TableName=TABLE, Item=to_item(closed),
                                        ConditionExpression="attribute_not_exists(#p) OR #s <> :closed",
                                        ExpressionAttributeNames={"#p": "period", "#s": "status"},
                                        ExpressionAttributeValues={":closed": {"S": "closed"}})
    except ClientError as exc:
        if aws.error_code(exc) == "ConditionalCheckFailedException":
            raise Refused("already_closed", f"{period} was closed while this close ran") from None
        raise
    return closed


def reopen(period: str, team: str, reason: str) -> dict:
    _valid(period)
    _may(team)
    if not (reason or "").strip():
        raise Refused("reason_required", "say why the period is reopened")
    row = get(period)
    if not row or row.get("status") != "closed":
        raise Refused("not_closed", f"{period} is not closed")
    history = list(row.get("history") or []) + [{"action": "reopen", "team": team, "at": timeutil.now_iso(),
                                                  "reason": reason.strip()}]
    row = dict(row, status="reopened", history=history)
    _put(row)
    return row


def check(period: str, view) -> dict:
    """A closed period booked again: does it still say what it said when it was closed?"""
    _valid(period)
    row = get(period)
    if not row or row.get("status") != "closed":
        raise Refused("not_closed", f"{period} is not closed")
    days = journal.period_days(period)
    view.load_days(days[0], days[-1])
    lines, problems, differing = [], [], []
    for day in days:
        booked, unreadable = journal.lines_of_all(view.transactions_on(day))
        lines += booked
        problems += unreadable
        compared = gl_compare.build(day, view)
        if not compared["agrees"]:
            differing.append({"day": day, **{name: count for name, count in compared["counts"].items() if count}})
    now = journal.digest(lines)
    return {"period": period, "closed_at": row.get("closed_at"), "digest_at_close": row.get("digest"), "digest_now": now,
            "unchanged": now == row.get("digest") and not problems, "lines_at_close": row.get("lines"),
            "lines_now": len(lines), "gl_journal_differs": differing, "unreadable": problems}


def _put(row: dict) -> None:
    aws.client("dynamodb").put_item(TableName=TABLE, Item=to_item(row))
