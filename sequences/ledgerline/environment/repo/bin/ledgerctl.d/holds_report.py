"""ledgerctl frozen and ledgerctl holds-report (docs/runbooks/console-reports.md).

    ledgerctl frozen [--no-money]                          merchants the next payout run will not pay, and why
    ledgerctl holds-report [--since D] [--until D] [--as-of D] [--team T]
                                                           holds placed and lifted per team, active holds by
                                                           age, holds nobody has touched for a month
    ledgerctl holds-report --held-on DATE                  which holds stopped which merchants on a day

Both read the holds the way the payout run does (common/holds.py) and the merchants' status.
"""

from __future__ import annotations

import datetime as dt

from common import console_cli


def cmd_frozen(args) -> int:
    from common import console_reports
    merchants, holds, money = console_reports.load(with_money=not args.no_money)
    rows = console_reports.frozen(merchants, holds, money, console_cli.day(None))

    def table(rows):
        console_cli.columns(rows, [("merchant_id", "merchant", 20), ("status", "status", 9), ("why", "why", 16),
                                   ("frozen_since", "since", 21), ("days", "days", 5), ("teams", "teams", 22),
                                   ("hold_ids", "holds", 0)])
        for row in rows:
            if row["waiting"]:
                print(f"  {row['merchant_id']} waiting: " + ", ".join(f"{k} {v}" for k, v in row["waiting"].items()))
        print(f"{len(rows)} merchant(s) not paid by the next payout run")
    for row in rows:
        row["hold_ids"] = [h["hold_id"] for h in row["holds"]]
    console_cli.emit(args, rows, table)
    return 0


def cmd_report(args) -> int:
    from common import console_reports, holds
    every = holds.all_holds()
    if args.team:
        every = [h for h in every if h["placed_by"] == args.team]
    if args.held_on:
        found = console_reports.held_on(every, console_cli.day(args.held_on))

        def table(found):
            for merchant, ids in found.items():
                print(f"{merchant:<20} {' '.join(ids)}")
            print(f"{len(found)} merchant(s) held on {args.held_on}")
        console_cli.emit(args, found, table)
        return 0
    as_of = console_cli.day(args.as_of)
    until = console_cli.day(args.until, as_of)
    since = console_cli.day(args.since, until - dt.timedelta(days=30))
    report = console_reports.hold_report(every, since, until, as_of)

    def table(report):
        print(f"payout holds {report['since']} .. {report['until']} (ages as of {report['as_of']})")
        print(f"  {'team':<12} {'placed':>6} {'lifted':>6} {'active':>6} {'median days':>11} {'longest':>7}")
        for name, row in report["by_team"].items():
            median = "-" if row["median_days_to_lift"] is None else row["median_days_to_lift"]
            longest = "-" if row["longest_days_to_lift"] is None else row["longest_days_to_lift"]
            print(f"  {name:<12} {row['placed']:>6} {row['lifted']:>6} {row['active']:>6} {median:>11} {longest:>7}")
        print("  active holds by age: " + ", ".join(f"{label} {count}" for label, count in report["active_by_age"].items()))
        if report["stale"]:
            print(f"  untouched for {console_reports.STALE_DAYS} days or more (the placing team restates or lifts them):")
            for row in report["stale"]:
                print(f"    {row['hold_id']:<16} {row['merchant_id']:<20} {row['placed_by']:<12} "
                      f"last changed {row['last_changed']} ({row['untouched_days']} days)")
    console_cli.emit(args, report, table)
    return 0


def register(sub) -> None:
    p = sub.add_parser("frozen", help="merchants the next payout run will not pay (suspended or held), with their money")
    p.add_argument("--no-money", action="store_true", help="do not read balances")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_frozen, args))
    p = sub.add_parser("holds-report", help="payout holds per team: placed, lifted, active by age, untouched")
    p.add_argument("--since", metavar="YYYY-MM-DD", help="default: 30 days before --until")
    p.add_argument("--until", metavar="YYYY-MM-DD", help="default: --as-of")
    p.add_argument("--as-of", metavar="YYYY-MM-DD", help="the day ages are counted to (default: today)")
    p.add_argument("--team", choices=console_cli.TEAMS)
    p.add_argument("--held-on", metavar="YYYY-MM-DD", help="instead: which holds stopped which merchants that day")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_report, args))
