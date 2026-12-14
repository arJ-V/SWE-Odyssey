"""The daily trial balance (docs/runbooks/finance-trial-balance.md).

For one day (UTC): every ledger transaction posted that day is booked by the GL mapping
(common/journal.py), and the lines are added up per GL account and currency. Each currency must
balance: its debits equal its credits. It is a trial balance of the day's movements, the same
lines the GL export sends finance for the day; the balances of the GL accounts are kept in
finance's general ledger, not here. A period's trial balance (combine) is the sum of its days'.

The trial balance refuses to run, as the GL export refuses to export, when:

- a posting rule that moves money has no GL mapping, or a mapping does not balance
  (`mapping_problems`): every day would be wrong;
- a transaction of the day has a type the mapping does not book (`unmapped_types`), or amounts
  its mapping cannot read: that day would leave money out.
"""

from __future__ import annotations

from common import journal

import report_files

STATUS_BALANCED = "balanced"
STATUS_UNBALANCED = "unbalanced"


class Refused(RuntimeError):
    def __init__(self, code: str, detail: str, problems: list[dict]):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.problems = code, detail, problems


def check_mapping() -> None:
    problems = journal.mapping_problems()
    if problems:
        names = sorted({problem["txn_type"] for problem in problems})
        raise Refused("mapping_incomplete", f"the GL mapping cannot book {', '.join(names)}", problems)


def _rows(moved: dict[tuple[str, str], dict]) -> list[dict]:
    names = report_files.gl_names()
    return [{"gl_account": gl_account, "gl_name": names.get(gl_account, ""), "currency": currency,
             "debit": values["debit"], "credit": values["credit"], "net": values["debit"] - values["credit"],
             "lines": values["lines"]} for (gl_account, currency), values in sorted(moved.items())]


def _totals(rows: list[dict]) -> list[dict]:
    per_currency: dict[str, dict] = {}
    for row in rows:
        total = per_currency.setdefault(row["currency"], {"currency": row["currency"], "debit": 0, "credit": 0})
        total["debit"] += row["debit"]
        total["credit"] += row["credit"]
    for total in per_currency.values():
        total["difference"] = total["debit"] - total["credit"]
    return [per_currency[currency] for currency in sorted(per_currency)]


def _warnings(rows: list[dict]) -> list[str]:
    unnamed = sorted({row["gl_account"] for row in rows if not row["gl_name"]})
    return [f"GL account {gl} has no name in contracts/report_columns.yaml" for gl in unnamed]


def build(day: str, view) -> dict:
    """The trial balance of `day`. `view` is a LedgerView."""
    check_mapping()
    lines, problems = journal.lines_of_all(view.transactions_on(day))
    if problems:
        raise Refused("unreadable_transactions", f"{len(problems)} transaction(s) of {day} cannot be booked", problems)
    unmapped = journal.unmapped_types(lines)
    if unmapped:
        listed = ", ".join(f"{name} ({count})" for name, count in unmapped.items())
        raise Refused("unmapped_types", f"{day} has transaction types without a GL mapping: {listed}",
                      [{"txn_type": name, "transactions": count} for name, count in unmapped.items()])

    rows = _rows(journal.totals_by_account(lines))
    uneven = journal.out_of_balance(lines)
    return {
        "report": "trial_balance",
        "day": day,
        "status": STATUS_UNBALANCED if uneven else STATUS_BALANCED,
        "out_of_balance": uneven,
        "rows": rows,
        "totals": _totals(rows),
        "by_type": [dict({"txn_type": txn_type, "currency": currency}, **values)
                    for (txn_type, currency), values in journal.totals_by_type(lines).items()],
        "transactions": len({line["txn_ref"] for line in lines}),
        "lines": len(lines),
        "digest": journal.digest(lines),
        "warnings": _warnings(rows),
    }


def tables(report: dict) -> dict:
    return {"trial_balance": (report["rows"], None), "journal_by_type": (report["by_type"], None)}


def combine(period: str, reports: list[dict]) -> dict:
    """The trial balance of a period: the sum of its days' reports (each balanced)."""
    moved: dict[tuple[str, str], dict] = {}
    by_type: dict[tuple[str, str], dict] = {}
    for report in reports:
        for row in report["rows"]:
            total = moved.setdefault((row["gl_account"], row["currency"]), {"debit": 0, "credit": 0, "lines": 0})
            for name in total:
                total[name] += int(row.get(name, 0))
        for row in report.get("by_type", []):
            total = by_type.setdefault((row["txn_type"], row["currency"]),
                                       {"transactions": 0, "lines": 0, "debit": 0, "credit": 0})
            for name in total:
                total[name] += int(row.get(name, 0))
    rows = _rows(moved)
    totals = _totals(rows)
    uneven = {total["currency"]: total["difference"] for total in totals if total["difference"]}
    return {
        "report": "trial_balance", "period": period, "status": STATUS_UNBALANCED if uneven else STATUS_BALANCED,
        "out_of_balance": uneven, "rows": rows, "totals": totals,
        "by_type": [dict({"txn_type": t, "currency": c}, **v) for (t, c), v in sorted(by_type.items())],
        "days": [report["day"] for report in reports],
        "transactions": sum(report.get("transactions", 0) for report in reports),
        "lines": sum(report.get("lines", 0) for report in reports),
        "warnings": _warnings(rows),
    }
