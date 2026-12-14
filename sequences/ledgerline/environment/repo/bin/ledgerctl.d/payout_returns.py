"""ledgerctl payout-returns (docs/runbooks/payouts-returns.md).

    ledgerctl payout-returns list [--status S] [--merchant M] [--open]   returned payouts, oldest first
    ledgerctl payout-returns show RETURN_ID                              one return: what came back, why, its history,
                                                                         the payout and its notes in the ledger
    ledgerctl payout-returns ready RETURN_ID --as TEAM --reason TEXT     send it again with the merchant's next run
    ledgerctl payout-returns close RETURN_ID --as TEAM --reason TEXT     never send it again

Reading commands read `payout_returns` the way ll-payouts does (services/payouts/resend.py);
`ready` and `close` ask ll-payout-returns, which checks the team against the rail registry and keeps
the decision in the return's history.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from common import console_cli

STATUSES = ("ready", "waiting", "resent", "closed")
OPEN = ("ready", "waiting")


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


def _rows(args) -> list[dict]:
    shared = _payouts()
    import returns
    rows = returns.all_returns()
    if getattr(args, "merchant", None):
        rows = [row for row in rows if row["merchant_id"] == args.merchant]
    if getattr(args, "open", False):
        rows = [row for row in rows if row.get("status") in OPEN]
    if getattr(args, "status", None):
        rows = [row for row in rows if row.get("status") == args.status]
    for row in rows:
        row["shown_amount"] = shared.amount(row.get("amount"), row.get("currency"))
    return rows


def cmd_list(args) -> int:
    rows = _rows(args)

    def table(rows):
        console_cli.columns(rows, [("return_id", "return", 25), ("merchant_id", "merchant", 18), ("account_id", "account", 18),
                                   ("shown_amount", "amount", 15), ("rail", "rail", 15), ("reason", "reason", 13),
                                   ("action", "action", 16), ("status", "status", 8), ("returned_on", "returned", 10),
                                   ("checks", "checks", 0)])
        print(f"{len(rows)} return(s)")
    console_cli.emit(args, rows, table)
    return 0


def cmd_show(args) -> int:
    shared = _payouts()
    import annotate
    import recon
    import returns
    row = returns.get(args.return_id)
    if row is None:
        print(f"no return {args.return_id}", file=sys.stderr)
        return 1
    entries = annotate.payout_entries(row["payout_ref"], row["account_id"])
    detail = {"return": row, "recon": recon.get(args.return_id),
              "payout_entries": [{"ledger_account": e["account_id"], "seq": e["seq"], "side": e["side"], "amount": e["amount"],
                                  "posted_at": e.get("posted_at"), "note": e.get("note")} for e in entries]}
    if row.get("resend_ref"):
        detail["sent_again"] = {"ref": row["resend_ref"], "run_id": row.get("resend_run"), "rail": row.get("resend_rail"),
                                "recon": recon.get(row["resend_ref"]), "returned_again": returns.get(row["resend_ref"])}

    def text(detail):
        r = detail["return"]
        print(f"return {r['return_id']} of payout {r['payout_ref']} ({r['merchant_id']}, {r['account_id']})")
        print(f"  {shared.amount(r.get('amount'), r.get('currency'))} by {r['rail']}, {r['kind']} on {r['returned_on']}: "
              f"{r['reason']} ({r.get('meaning')})")
        print(f"  status {r['status']}; action {r['action']}" + (f"; checks: {', '.join(r['checks'])}" if r.get("checks") else ""))
        if r.get("resend_of"):
            print(f"  this payout had been returned before: {r['resend_of']}")
        for entry in r.get("history") or []:
            print(f"  {entry['at']}  {entry['by']:<18} {entry['action']:<9} {entry.get('detail')}")
        if detail.get("sent_again"):
            again = detail["sent_again"]
            status = (again.get("recon") or {}).get("status", "not acknowledged yet")
            print(f"  sent again as {again['ref']} in run {again['run_id']} by {again['rail']}: {status}")
        for entry in detail["payout_entries"]:
            print(f"  entry {entry['ledger_account']}#{entry['seq']} {entry['side']} {entry['amount']}: {entry.get('note') or '-'}")
    console_cli.emit(args, detail, text)
    return 0


def cmd_decide(args) -> int:
    shared = _payouts()
    ok, answer = shared.invoke(shared.RETURNS_FUNCTION, {"action": args.decision, "return_id": args.return_id,
                                                         "team": args.operator, "reason": args.reason})
    if not ok:
        return shared.refused(answer)
    row = answer["return"]
    print(f"{row['return_id']}: {row['status']} ({args.operator})")
    return 0


def register(sub) -> None:
    group = sub.add_parser("payout-returns", help="payouts the rails sent back: list, show, ready, close").add_subparsers(
        dest="sub", required=True)
    p = group.add_parser("list", help="returned payouts, oldest first")
    p.add_argument("--status", choices=STATUSES)
    p.add_argument("--merchant")
    p.add_argument("--open", action="store_true", help="ready or waiting only")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_list, args))
    p = group.add_parser("show", help="one return with its history, the payout and its notes")
    p.add_argument("return_id")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_show, args))
    for decision, text in (("ready", "send the return again with the merchant's next payout run"),
                           ("close", "never send the return again (the reason says what happens instead)")):
        p = group.add_parser(decision, help=text)
        p.add_argument("return_id")
        p.add_argument("--reason", required=True)
        console_cli.add_team(p)
        p.set_defaults(run=lambda args, decision=decision: console_cli.run(cmd_decide, _with(args, decision=decision)))


def _with(args, **values):
    for name, value in values.items():
        setattr(args, name, value)
    return args
