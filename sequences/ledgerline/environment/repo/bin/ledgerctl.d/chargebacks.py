"""ledgerctl chargebacks list|show (docs/runbooks/processor-chargebacks.md).

`list` reads `processor_disputes` as ll-processor-files kept them, with totals per currency; `show`
also checks one dispute against the ledger as it is now, writing nothing.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from common import console_cli

STATUSES = ("held", "hold_differs", "not_held", "released", "lost_posted", "decision_not_posted", "closed",
            "charge_missing", "currency_differs")


def _shared():
    name = "ledgerctl_plugins._risk"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("_risk.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    shared = sys.modules[name]
    shared.use()
    return shared


def cmd_list(args) -> int:
    shared = _shared()
    import processor_chargebacks
    rows = processor_chargebacks.disputes(args.day, args.merchant, args.status)
    for row in rows:
        row["shown_amount"] = shared.amount(row.get("amount"), row.get("currency"))
        row["shown_held"] = shared.amount(row.get("held"), row.get("currency"))

    def table(rows):
        console_cli.columns(rows, [("dispute_id", "dispute", 22), ("merchant_id", "merchant", 18), ("processor_status", "processor", 15),
                                   ("shown_amount", "disputed", 13), ("shown_held", "held", 13), ("status", "status", 20),
                                   ("opened_on", "opened", 0)])
        counts, totals = {}, {}
        for row in rows:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
            t = totals.setdefault(row["currency"], [0, 0, 0])
            t[0] += int(row["amount"]) if row.get("outcome") == "open" else 0
            t[1] += int(row.get("held") or 0) if row.get("outcome") == "open" else 0
            t[2] += int(row.get("held") or 0)
        print(f"{len(rows)} dispute(s): {dict(sorted(counts.items()))}")
        for currency, (open_, held_open, held) in sorted(totals.items()):
            print(f"  {currency}: disputed and open {shared.amount(open_, currency)}, held for them "
                  f"{shared.amount(held_open, currency)}, held in all {shared.amount(held, currency)}")
    console_cli.emit(args, rows, table)
    return 0


def cmd_show(args) -> int:
    shared = _shared()
    import processor_chargebacks
    found = processor_chargebacks.recheck(args.dispute_id)
    if found is None:
        print(f"no reported dispute {args.dispute_id}", file=sys.stderr)
        return 1

    def text(found):
        kept, now = found["kept"], found["now"]
        currency = kept["currency"]
        print(f"{kept['dispute_id']} on charge {kept['charge_id']}: {kept['processor_status']} ({kept.get('reason')}), "
              f"{shared.amount(kept['amount'], currency)}, opened {kept['opened_on']}"
              + (f", decided {kept['decided_on']}" if kept.get("decided_on") else ""))
        if kept.get("capture_ref"):
            print(f"  capture {kept['capture_ref']} of {kept['merchant_id']} ({kept['account_id']}), "
                  f"{shared.amount(kept.get('captured'), currency)}")
        print(f"  when {kept['file']} was read: {kept['status']}, held {shared.amount(kept.get('held'), currency)}")
        print(f"  now: {now['status']}, held {shared.amount(now.get('held'), currency)}")
        for posting in now.get("postings") or []:
            print(f"    {posting['posted_at']}  {posting['stage']:<9} {shared.amount(posting['amount'], currency):>14}  {posting['txn_ref']}")
    console_cli.emit(args, found, text)
    return 0


def register(sub) -> None:
    group = sub.add_parser("chargebacks", help="the processor's dispute reports against the ledger: list, show"
                           ).add_subparsers(dest="sub", required=True)
    p = group.add_parser("list", help="disputes the processor reported, as checked")
    p.add_argument("--day")
    p.add_argument("--merchant")
    p.add_argument("--status", choices=STATUSES)
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_list, args))
    p = group.add_parser("show", help="one dispute, checked again against the ledger")
    p.add_argument("dispute_id")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_show, args))
