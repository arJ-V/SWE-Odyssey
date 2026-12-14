"""ledgerctl lifecycle: a merchant's status (docs/runbooks/console-lifecycle.md).

    ledgerctl lifecycle show MERCHANT                              status, its history, KYC, holds, payable
    ledgerctl lifecycle suspend MERCHANT --reason R [--case C] --as TEAM
    ledgerctl lifecycle reinstate MERCHANT --reason R --as TEAM
    ledgerctl lifecycle check-close MERCHANT                       what stands in the way of closing
    ledgerctl lifecycle close MERCHANT --reason R [--case C] --as finance-ops
"""

from __future__ import annotations

import datetime as dt
import json
import sys

from common import console_cli


def _merchant(merchant_id: str) -> dict:
    from common import merchants
    found = merchants.get(merchant_id)
    if found is None:
        raise SystemExit(f"no merchant {merchant_id}")
    return found


def cmd_show(args) -> int:
    from common import console_kyc, console_lifecycle, holds
    merchant = _merchant(args.merchant)
    today = console_cli.day(None)
    active = holds.active_for(merchant["merchant_id"])
    out = {"merchant_id": merchant["merchant_id"], "name": merchant.get("name"),
           "status": console_lifecycle.status_of(merchant), "paid_by_payout_runs":
               console_lifecycle.is_payable(merchant) and not active,
           "suspension": merchant.get("suspension"), "timeline": console_lifecycle.timeline(merchant),
           "kyc": console_kyc.effective_state(merchant, today),
           "active_holds": [{"hold_id": h["hold_id"], "placed_by": h["placed_by"], "placed_at": h["placed_at"]}
                            for h in active],
           "accounts": [{"account_id": a["account_id"], "status": a.get("status", "open"), "currency": a.get("currency")}
                        for a in merchant.get("accounts") or []]}

    def table(out):
        print(f"{out['merchant_id']} ({out['name']}): {out['status']}; KYC {out['kyc']}; "
              f"{'paid' if out['paid_by_payout_runs'] else 'not paid'} by payout runs")
        for step in out["timeline"]:
            print(f"  {step.get('at', ''):<21} {step.get('by', ''):<12} {step.get('change', ''):<10} -> "
                  f"{step.get('to', ''):<10} {step.get('case', '') or ''} {step.get('reason', '') or ''}".rstrip())
        for hold in out["active_holds"]:
            print(f"  active hold {hold['hold_id']} placed by {hold['placed_by']} at {hold['placed_at']}")
        print("  accounts: " + ", ".join(f"{a['account_id']} ({a['status']}, {a['currency']})" for a in out["accounts"]))
    console_cli.emit(args, out, table)
    return 0


def cmd_suspend(args) -> int:
    body = {"merchant_id": args.merchant, "reason": args.reason}
    if args.case:
        body["case"] = args.case
    print(json.dumps(console_cli.job("merchant.suspend", body, args.operator), indent=1, sort_keys=True))
    return 0


def cmd_reinstate(args) -> int:
    answer = console_cli.job("merchant.reinstate", {"merchant_id": args.merchant, "reason": args.reason}, args.operator)
    print(json.dumps(answer, indent=1, sort_keys=True))
    if answer.get("active_holds"):
        print(f"reinstated; payouts still stop while these holds are active: {', '.join(answer['active_holds'])}",
              file=sys.stderr)
    return 0


def closure(merchant: dict) -> dict:
    """What closing the merchant would find: its money by ledger account, what is not zero, the
    active holds (they do not stop a closure, but whoever placed one should know)."""
    from common import console_lifecycle, holds
    money = console_lifecycle.merchant_money(merchant)
    return {"merchant_id": merchant["merchant_id"], "status": console_lifecycle.status_of(merchant),
            "observed_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "balances": money, "outstanding": {k: v for k, v in money.items() if v},
            "active_holds": [h["hold_id"] for h in holds.active_for(merchant["merchant_id"])]}


def cmd_check_close(args) -> int:
    found = closure(_merchant(args.merchant))

    def table(found):
        print(f"{found['merchant_id']} ({found['status']}), balances observed at {found['observed_at']}:")
        for name, balance in sorted(found["balances"].items()):
            print(f"  {name:<34} {balance:>12}{'   <- not zero' if balance else ''}")
        if found["active_holds"]:
            print(f"  active holds (tell the teams that placed them): {', '.join(found['active_holds'])}")
        print("can be closed" if not found["outstanding"] else "cannot be closed: the merchant's money is not all paid out")
    console_cli.emit(args, found, table)
    return 0 if not found["outstanding"] else 1


def cmd_close(args) -> int:
    found = closure(_merchant(args.merchant))
    body = {"merchant_id": args.merchant, "reason": args.reason, "balances": found["balances"],
            "observed_at": found["observed_at"]}
    if args.case:
        body["case"] = args.case
    print(json.dumps(console_cli.job("merchant.close", body, args.operator), indent=1, sort_keys=True))
    return 0


def register(sub) -> None:
    group = sub.add_parser("lifecycle", help="a merchant's status: show, suspend, reinstate, close (console)"
                           ).add_subparsers(dest="sub", required=True)
    p = group.add_parser("show", help="status, its history, KYC state, active holds")
    p.add_argument("merchant")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_show, args))
    p = group.add_parser("suspend", help="stop doing business with a merchant until the same team reinstates it")
    p.add_argument("merchant")
    p.add_argument("--reason", required=True)
    p.add_argument("--case")
    console_cli.add_team(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_suspend, args))
    p = group.add_parser("reinstate", help="end a suspension")
    p.add_argument("merchant")
    p.add_argument("--reason", required=True)
    console_cli.add_team(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_reinstate, args))
    p = group.add_parser("check-close", help="the merchant's money and what stands in the way of closing")
    p.add_argument("merchant")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_check_close, args))
    p = group.add_parser("close", help="end the relationship (all of the merchant's money must be at zero)")
    p.add_argument("merchant")
    p.add_argument("--reason", required=True)
    p.add_argument("--case")
    console_cli.add_team(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_close, args))
