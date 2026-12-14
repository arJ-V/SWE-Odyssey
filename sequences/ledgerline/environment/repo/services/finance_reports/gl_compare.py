"""The ledger against the GL journal, for one day (docs/runbooks/finance-gl-journal.md).

What the ledger books for the day's transactions (common/journal.py) is compared, line by line,
with what ll-gl-export booked from the events (`gl_journal`). They agree when every line is in
both with the same GL account, side, amount and currency. A difference means the GL export did not
receive an event, received it twice under another line, or booked it otherwise than the ledger
did; finance does not export a day it cannot reconcile.

Two journals that agree can both be wrong in the same way (the mapping is shared): the trial
balance's own checks cover the mapping.
"""

from __future__ import annotations

from common import journal

PROBLEMS = ("missing_in_gl", "missing_in_ledger", "differs", "unmapped_in_gl")


def build(day: str, view) -> dict:
    ledger, problems = journal.lines_of_all(view.transactions_on(day))
    gl = journal.gl_lines(day)
    differences = journal.compare(ledger, gl)
    counts = {problem: 0 for problem in PROBLEMS}
    for row in differences:
        counts[row["problem"]] += 1
    ours, theirs = journal.totals_by_account(ledger), journal.totals_by_account(gl)
    totals = []
    for gl_account, currency in sorted(set(ours) | set(theirs)):
        mine = ours.get((gl_account, currency), {"debit": 0, "credit": 0})
        other = theirs.get((gl_account, currency), {"debit": 0, "credit": 0})
        totals.append({"gl_account": gl_account, "currency": currency, "ledger_debit": mine["debit"],
                       "ledger_credit": mine["credit"], "gl_debit": other["debit"], "gl_credit": other["credit"],
                       "agrees": mine["debit"] == other["debit"] and mine["credit"] == other["credit"]})
    return {
        "report": "gl_compare",
        "day": day,
        "agrees": not differences and not problems,
        "ledger_lines": len(ledger),
        "gl_lines": len(gl),
        "counts": counts,
        "differences": differences,
        "unmapped": journal.unmapped_types(ledger),
        "unreadable": problems,
        "totals": totals,
        "ledger_digest": journal.digest([line for line in ledger if not line.get("unmapped")]),
    }


def tables(report: dict) -> dict:
    return {"gl_differences": (report["differences"], None)}
