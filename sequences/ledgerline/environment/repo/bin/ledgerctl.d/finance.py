"""ledgerctl finance (docs/runbooks/finance-reports.md and the finance-* runbooks it lists).

    ledgerctl finance trial-balance [--date D]                    the day's trial balance by GL account and currency
    ledgerctl finance balances [--date D] [--merchant M]          merchant accounts at the end of the day, per role
    ledgerctl finance settlement [--date D] [--merchant M]        the settlements through the day, by settled type
                                 [--entries]                      ... and the entries each net is made of
    ledgerctl finance gl-compare [--date D]                       the ledger against the GL journal, line by line
    ledgerctl finance run [--date D]                              ask ll-finance-reports for the day's reports (kept in S3)
    ledgerctl finance reports [--date D | --period P]             the report files kept for a day or a closed period
    ledgerctl finance periods                                     closed and reopened periods
    ledgerctl finance check-period PERIOD                         book a closed period again and compare
    ledgerctl finance close PERIOD --as TEAM                      close a month (finance-ops)
    ledgerctl finance reopen PERIOD --as TEAM --reason TEXT       reopen it (finance-ops)

The date is a UTC day; without --date, yesterday, as the nightly run. Reading commands build the
report here, with the modules ll-finance-reports runs, and keep nothing; `run` and the period
commands go through the function, which keeps the files and checks the team.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from common import console_cli


def _finance():
    name = "ledgerctl_plugins._finance"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("_finance.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    shared = sys.modules[name]
    shared.use()
    return shared


def _view():
    import ledger_view
    return ledger_view.LedgerView()


def _refusal(shared, refused) -> int:
    problems = getattr(refused, "problems", None) or getattr(refused, "extra", {}).get("problems")
    return shared.refused({"error": refused.code, "detail": refused.detail, "problems": problems})


def _totals(rows: list[dict], names: list[str]) -> None:
    from common import journal
    for row in rows:
        print(f"  {row['currency']}: " + ", ".join(f"{name} {journal.shown(row.get(name, 0))}" for name in names))


# --- reports -------------------------------------------------------------------------------------

def cmd_trial_balance(args) -> int:
    shared = _finance()
    import report_files
    import trial_balance
    day = shared.day(args.date)
    try:
        report = trial_balance.build(day, _view())
    except trial_balance.Refused as refused:
        return _refusal(shared, refused)

    def table(report):
        print(f"trial balance {report['day']} (the day's movements): {report['status']}, "
              f"{report['transactions']} transactions, {report['lines']} lines")
        shared.print_table(report_files.table("trial_balance", report["rows"]))
        print("totals:")
        _totals(report["totals"], ["debit", "credit", "difference"])
        if args.by_type:
            print("by transaction type:")
            shared.print_table(report_files.table("journal_by_type", report["by_type"]))
        for warning in report["warnings"]:
            print(f"warning: {warning}")
    console_cli.emit(args, report, table)
    return 0 if report["status"] == trial_balance.STATUS_BALANCED else 1


def cmd_balances(args) -> int:
    shared = _finance()
    import merchant_balances
    import report_files
    report = merchant_balances.build(shared.day(args.date), _view(), args.merchant)

    def table(report):
        print(f"merchant balances at the end of {report['day']} (credits less debits, from the entries)")
        shared.print_table(report_files.table("merchant_balances", report["rows"]))
        if report["platform"]:
            print("platform accounts:")
            shared.print_table(report_files.table("platform_balances", report["platform"]))
        print("totals:")
        _totals(report["totals"], report_files.role_suffixes())
    console_cli.emit(args, report, table)
    return 0


def cmd_settlement(args) -> int:
    shared = _finance()
    import report_files
    import settlement_report
    from common import journal
    report = settlement_report.build(shared.day(args.date), _view(), args.merchant, with_entries=args.entries)

    def table(report):
        print(f"settlements through {report['day']}; settled types (ll-settlement-compute): "
              f"{', '.join(report['settled_types'])}")
        shared.print_table(report_files.table("settlement", report["rows"], settled_types=report["columns"]))
        for row in report["rows"]:
            if row["left_on_pending"]:
                print(f"{row['account']}: left on pending (types settlement does not move): "
                      + ", ".join(f"{name} {journal.shown(value)}" for name, value in row["left_on_pending"].items()))
        for problem in report["problems"]:
            print(f"problem: {problem['settlement_ref']}: {problem['problem']}")
        if args.entries and report["entries"]:
            print("entries:")
            shared.print_table(report_files.table("settlement_entries", report["entries"]))
    console_cli.emit(args, report, table)
    return 0 if settlement_report.clean(report) else 1


def cmd_gl_compare(args) -> int:
    shared = _finance()
    import gl_compare
    import report_files
    report = gl_compare.build(shared.day(args.date), _view())

    def table(report):
        state = "agree" if report["agrees"] else "differ"
        print(f"{report['day']}: ledger {report['ledger_lines']} lines, GL journal {report['gl_lines']} lines: {state}")
        if report["differences"]:
            shared.print_table(report_files.table("gl_differences", report["differences"]))
        for problem in report["unreadable"]:
            print(f"cannot book {problem['txn_ref']}: {problem['problem']}")
    console_cli.emit(args, report, table)
    return 0 if report["agrees"] else 1


def cmd_run(args) -> int:
    shared = _finance()
    ok, answer = shared.invoke({"day": shared.day(args.date)})
    if not ok:
        return shared.refused(answer)
    console_cli.emit(args, answer, None)
    return 1 if answer.get("failed") else 0


def cmd_reports(args) -> int:
    shared = _finance()
    import report_files
    folder = f"close/{args.period}" if args.period else shared.day(args.date)
    keys = report_files.listing(folder)
    console_cli.emit(args, {"folder": folder, "keys": keys}, lambda data: print("\n".join(data["keys"]) or
                                                                                f"no reports kept for {folder}"))
    return 0


# --- periods -------------------------------------------------------------------------------------

def cmd_periods(args) -> int:
    _finance()
    import periods
    rows = periods.all_periods()

    def table(rows):
        console_cli.columns([dict(row, problems=(row.get("last_attempt") or {}).get("problem_count", ""))
                             for row in rows],
                            [("period", "period", 8), ("status", "status", 9), ("closed_by", "closed by", 12),
                             ("closed_at", "closed at", 21), ("lines", "lines", 7), ("problems", "last failed checks", 0)])
    console_cli.emit(args, rows, table)
    return 0


def cmd_check_period(args) -> int:
    shared = _finance()
    import periods
    try:
        report = periods.check(args.period, _view())
    except periods.Refused as refused:
        return _refusal(shared, refused)

    def table(report):
        state = "unchanged" if report["unchanged"] else "CHANGED since the close"
        print(f"{report['period']} (closed {report['closed_at']}): {state}; lines {report['lines_at_close']} "
              f"then, {report['lines_now']} now")
        for day in report["gl_journal_differs"]:
            print(f"  GL journal differs on {day['day']}: "
                  + ", ".join(f"{k} {v}" for k, v in day.items() if k != "day"))
    console_cli.emit(args, report, table)
    return 0 if report["unchanged"] and not report["gl_journal_differs"] else 1


def _period_action(args, action: str) -> int:
    shared = _finance()
    payload = {"period": args.period, "action": action, "team": args.operator}
    if action == "reopen":
        payload["reason"] = args.reason
    ok, answer = shared.invoke(payload)
    if not ok:
        return shared.refused(answer)
    console_cli.emit(args, answer, None)
    return 0


def register(sub) -> None:
    group = sub.add_parser("finance", help="finance's reports: trial balance, merchant balances, settlement, "
                                           "GL journal, period close").add_subparsers(dest="sub", required=True)

    p = group.add_parser("trial-balance", help="the day's trial balance by GL account and currency")
    p.add_argument("--date")
    p.add_argument("--by-type", action="store_true", help="also the journal by transaction type")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_trial_balance, args))

    p = group.add_parser("balances", help="merchant accounts at the end of the day, per account role")
    p.add_argument("--date")
    p.add_argument("--merchant")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_balances, args))

    p = group.add_parser("settlement", help="the settlements through the day, by settled transaction type")
    p.add_argument("--date")
    p.add_argument("--merchant")
    p.add_argument("--entries", action="store_true", help="also the entries each net is made of")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_settlement, args))

    p = group.add_parser("gl-compare", help="the ledger against the GL journal, line by line")
    p.add_argument("--date")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_gl_compare, args))

    p = group.add_parser("run", help="ask ll-finance-reports for the day's reports, kept in S3")
    p.add_argument("--date")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_run, args))

    p = group.add_parser("reports", help="the report files kept for a day or a closed period")
    where = p.add_mutually_exclusive_group()
    where.add_argument("--date")
    where.add_argument("--period")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_reports, args))

    p = group.add_parser("periods", help="closed and reopened periods")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_periods, args))

    p = group.add_parser("check-period", help="book a closed period again and compare with its close")
    p.add_argument("period")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_check_period, args))

    p = group.add_parser("close", help="close a month whose books agree (finance-ops)")
    p.add_argument("period")
    console_cli.add_team(p)
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(lambda a: _period_action(a, "close"), args))

    p = group.add_parser("reopen", help="reopen a closed month (finance-ops), with the reason")
    p.add_argument("period")
    p.add_argument("--reason", required=True)
    console_cli.add_team(p)
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(lambda a: _period_action(a, "reopen"), args))
