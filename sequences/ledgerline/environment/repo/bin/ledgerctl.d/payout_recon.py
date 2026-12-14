"""ledgerctl payout-recon (docs/runbooks/payouts-reconciliation.md).

    ledgerctl payout-recon list [--status S] [--exceptions] [--run R]   what the rails said about each payment
    ledgerctl payout-recon run RUN_ID                                 one run, line by line: our files against the
                                                                      rails' answers and the returns
    ledgerctl payout-recon overdue [--as-of D] [--since D]            payouts the rails should have acknowledged
                                                                      by now and have not

`list` and `run` read `payout_recon` and `payout_returns` as ll-payout-returns writes them, and our
own payment files as the rails received them; `overdue` reads the payout transactions in the ledger
and the rails' acknowledgement deadlines (contracts/payout_rails.yaml).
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


def cmd_list(args) -> int:
    shared = _payouts()
    import recon
    rows = recon.all_rows()
    if args.status:
        rows = [row for row in rows if row.get("status") == args.status]
    if args.exceptions:
        rows = [row for row in rows if row.get("status") in recon.EXCEPTIONS]
    if args.run_id:
        rows = [row for row in rows if row.get("run_id") == args.run_id]
    for row in rows:
        row["ours"] = shared.amount(row.get("amount"))
        row["theirs"] = shared.amount(row.get("acknowledged_amount"), row.get("acknowledged_currency"))

    def table(rows):
        console_cli.columns(rows, [("ref", "reference", 25), ("status", "status", 17), ("rail", "rail", 15),
                                   ("run_id", "run", 18), ("account_id", "account", 18), ("ours", "ours", 13),
                                   ("theirs", "theirs", 17), ("reason", "reason", 0)])
        counts: dict[str, int] = {}
        for row in rows:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        print(f"{len(rows)} reference(s): " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none"))
    console_cli.emit(args, rows, table)
    return 0


def cmd_run(args) -> int:
    shared = _payouts()
    import rails
    import recon
    import returns
    from common import aws, settings
    from common.ledger_write import from_item
    item = aws.client("dynamodb").get_item(TableName=settings.PAYOUT_RUNS_TABLE, Key={"run_id": {"S": args.run_id}}).get("Item")
    run = from_item(item) if item else None
    lines = []
    for rail in rails.names():
        ours = recon.our_file(args.run_id, rail)
        if ours is None:
            continue
        for line in ours.lines:
            answer = recon.get(line["ref"]) or {}
            returned = returns.get(line["ref"]) or {}
            lines.append({"ref": line["ref"], "rail": rail, "account_id": line["account_id"],
                          "amount": shared.amount(line["amount"], line["currency"]),
                          "rail_says": answer.get("status", "no answer yet"), "reason": answer.get("reason") or returned.get("reason"),
                          "return": returned.get("status"),
                          "kind": "sent again" if line["ref"].startswith("rsd_") else "payout"})
    result = {"run_id": args.run_id, "recorded": run is not None, "lines": lines,
              "held": (run or {}).get("held", []), "resend_waiting": (run or {}).get("resend_waiting", [])}

    def table(result):
        if not result["recorded"]:
            print(f"run {result['run_id']}: no payout_runs row (files only)")
        console_cli.columns(result["lines"], [("ref", "reference", 25), ("kind", "kind", 11), ("rail", "rail", 15),
                                              ("account_id", "account", 18), ("amount", "amount", 15),
                                              ("rail_says", "rail says", 17), ("reason", "reason", 13), ("return", "return", 0)])
        print(f"{len(result['lines'])} line(s) in the run's payment files; {len(result['held'])} merchant(s) held; "
              f"{len(result['resend_waiting'])} return(s) waiting")
    if not lines and run is None:
        print(f"no payout run {args.run_id} and no payment files for it", file=sys.stderr)
        return 1
    console_cli.emit(args, result, table)
    return 0


def payouts_since(since: str) -> list[dict]:
    """Payout transactions posted since `since` (a scan of `transactions`, filtered)."""
    from common import aws, settings
    from common.ledger_write import from_item
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": settings.TRANSACTIONS_TABLE, "FilterExpression": "txn_type = :t AND posted_at >= :s",
                     "ExpressionAttributeValues": {":t": {"S": "payout"}, ":s": {"S": since}}}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: row["posted_at"])


def cmd_overdue(args) -> int:
    shared = _payouts()
    import recon
    as_of = console_cli.day(args.as_of)
    since = console_cli.day(args.since, as_of - dt.timedelta(days=14))
    found = recon.overdue(recon.all_rows(), payouts_since(since.isoformat()), as_of)
    for row in found:
        row["shown_amount"] = shared.amount(row["amount"])

    def table(found):
        console_cli.columns(found, [("txn_ref", "payout", 25), ("merchant_id", "merchant", 18), ("account_id", "account", 18),
                                    ("shown_amount", "amount", 13), ("rail", "rail", 15), ("posted_at", "sent", 21),
                                    ("due", "due", 0)])
        print(f"{len(found)} payout(s) sent since {since} without the rail's acknowledgement, due before {as_of}")
    console_cli.emit(args, found, table)
    return 0


def register(sub) -> None:
    group = sub.add_parser("payout-recon", help="what the rails acknowledged of our payment files").add_subparsers(
        dest="sub", required=True)
    p = group.add_parser("list", help="the rails' answer per payment reference")
    p.add_argument("--status", choices=("accepted", "returned", "rejected", "amount_differs", "account_differs",
                                        "currency_differs", "unknown_reference", "not_acknowledged"))
    p.add_argument("--exceptions", action="store_true", help="only what finance has to look at")
    p.add_argument("--run", dest="run_id", metavar="RUN_ID", help="one run's references only")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_list, args))
    p = group.add_parser("run", help="one payout run, line by line, with the rails' answers")
    p.add_argument("run_id")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_run, args))
    p = group.add_parser("overdue", help="payouts the rails should have acknowledged and have not")
    p.add_argument("--as-of", metavar="YYYY-MM-DD", help="default: today")
    p.add_argument("--since", metavar="YYYY-MM-DD", help="payouts sent from this day (default: 14 days before --as-of)")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_overdue, args))
