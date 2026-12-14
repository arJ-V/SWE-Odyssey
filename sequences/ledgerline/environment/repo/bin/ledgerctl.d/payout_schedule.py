"""ledgerctl payout-schedule (docs/runbooks/payouts-schedules.md, payouts-rails.md).

    ledgerctl payout-schedule preview [--date D] [--merchant M]   what the scheduled run of a day would do: per
                                                                  merchant due, paid or not and why; per account the
                                                                  payable amount and the rail
    ledgerctl payout-schedule catch-up --date D                   a missed scheduled run of a past day, under its run id
    ledgerctl payout-schedule check                               the rail registry, and terms naming a schedule or a
                                                                  rail it does not list

`preview` decides as ll-payouts does: the schedule from services/payouts/schedules.py, holds through
common/holds.py, the merchant's status, the rail from services/payouts/rails.py, the payable balance
of each merchant account. It moves nothing; the balances can change before the run.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path

from common import console_cli


def _payouts():
    name = "ledgerctl_plugins._payouts"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("_payouts.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    shared = sys.modules[name]
    shared.use()
    return shared


def preview(day: dt.date, only: str | None = None) -> dict:
    """The scheduled run of `day`, as ll-payouts would make it now."""
    shared = _payouts()
    import rails
    import schedules
    from common import accounts, holds, ledger_read, merchants, terms
    name = schedules.starting_schedule(day)
    result = {"date": day.isoformat(), "schedule": name, "run_id": schedules.run_id(name, day) if name else None,
              "merchants": []}
    if name is None:
        return result
    for merchant in merchants.all_merchants():
        if only and merchant["merchant_id"] != only:
            continue
        merchant_terms = terms.lookup(merchant["merchant_id"]) or {}
        schedule, problem = schedules.schedule_of(merchant_terms)
        row = {"merchant_id": merchant["merchant_id"], "schedule": schedule, "accounts": []}
        if problem:
            row["schedule_problem"] = f"terms say {merchant_terms.get('payout_schedule')!r}"
        if not schedules.is_due(schedule, day):
            row["outcome"] = "not_due"
        elif merchant.get("status") != "active":
            row["outcome"] = f"not_paid: status {merchant.get('status')}"
        else:
            active = holds.active_for(merchant["merchant_id"])
            if active:
                row["outcome"] = "held"
                row["holds"] = [hold["hold_id"] for hold in active]
            else:
                rail, why = rails.route(merchant_terms.get("payout_rail"), merchant_terms.get("currency", "USD"))
                for account_id in merchants.account_ids(merchant):
                    balance = ledger_read.balance_row(accounts.ledger_account(account_id, "merchant_payable")) or {}
                    payable = int(balance.get("balance", 0))
                    row["accounts"].append({"account_id": account_id, "payable": payable,
                                            "shown": shared.amount(payable, merchant_terms.get("currency", "USD")),
                                            "rail": rail, "routing": why})
                row["outcome"] = "paid" if any(a["payable"] > 0 for a in row["accounts"]) else "nothing_payable"
        result["merchants"].append(row)
    return result


def cmd_preview(args) -> int:
    result = preview(console_cli.day(args.date), args.merchant)

    def text(result):
        if result["schedule"] is None:
            print(f"{result['date']}: no scheduled payout run that day")
            return
        print(f"{result['date']}: run {result['run_id']} (started by the {result['schedule']} rule)")
        for row in result["merchants"]:
            if row["outcome"] == "not_due" and not args.all:
                continue
            extra = f" holds {' '.join(row['holds'])}" if row.get("holds") else ""
            problem = f" ({row['schedule_problem']})" if row.get("schedule_problem") else ""
            print(f"  {row['merchant_id']:<20} {row['schedule']:<7} {row['outcome']}{extra}{problem}")
            for account in row["accounts"]:
                routing = f" ({account['routing']})" if account.get("routing") else ""
                pays = account["shown"] if account["payable"] > 0 else "nothing payable"
                print(f"      {account['account_id']:<24} {pays:<18} {account['rail']}{routing}")
        counted = [r for r in result["merchants"] if r["outcome"] != "not_due"]
        print(f"{len(counted)} merchant(s) due, {sum(1 for r in counted if r['outcome'] == 'paid')} paid, "
              f"{sum(1 for r in counted if r['outcome'] == 'held')} held")
    console_cli.emit(args, result, text)
    return 0


def cmd_catch_up(args) -> int:
    shared = _payouts()
    import schedules
    day = console_cli.day(args.date)
    name = schedules.starting_schedule(day)
    if name is None:
        print(f"{day}: no scheduled payout run that day", file=sys.stderr)
        return 1
    ok, answer = shared.invoke("ll-payouts", {"schedule": name, "date": day.isoformat()})
    console_cli.emit(args, answer, None)
    return 0 if ok else 1


def cmd_check(args) -> int:
    _payouts()
    import rails
    import schedules
    from common import terms
    found = {"registry": rails.problems(), "terms": schedules.problems(terms.all_terms())}

    def text(found):
        for problem in found["registry"]:
            print(f"contracts/payout_rails.yaml: {problem}")
        for row in found["terms"]:
            print(f"{row['merchant_id']}: {row['field']} {row['value']!r} is not in the registry; read as {row['read_as']!r}")
        print(f"{len(found['registry'])} registry problem(s), {len(found['terms'])} merchant(s) with terms to correct")
    console_cli.emit(args, found, text)
    return 1 if found["registry"] else 0


def register(sub) -> None:
    group = sub.add_parser("payout-schedule", help="scheduled payout runs: preview, catch-up, check").add_subparsers(
        dest="sub", required=True)
    p = group.add_parser("preview", help="what the scheduled run of a day would pay, hold and route")
    p.add_argument("--date", metavar="YYYY-MM-DD", help="default: today")
    p.add_argument("--merchant")
    p.add_argument("--all", action="store_true", help="also list merchants not due that day")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_preview, args))
    p = group.add_parser("catch-up", help="run a missed scheduled run of a past day, under its own run id")
    p.add_argument("--date", required=True, metavar="YYYY-MM-DD")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_catch_up, args))
    p = group.add_parser("check", help="the rail registry, and terms naming schedules or rails it does not list")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_check, args))
