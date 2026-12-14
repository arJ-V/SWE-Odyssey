"""ledgerctl portal: what a merchant's dashboard shows, for support (docs/api-portal.md).

    ledgerctl portal accounts --merchant M
    ledgerctl portal payouts --merchant M --account A [--since D] [--until D] [--limit N] [--all]
    ledgerctl portal refunds --merchant M --account A [--since D] [--until D] [--limit N] [--all]
    ledgerctl portal disputes --merchant M --account A [--status open|won|lost] [--limit N] [--all]
    ledgerctl portal statements --merchant M --account A [--since D] [--until D] [--limit N] [--all]

(every list also takes --cursor C, the next_cursor of the page before)

Each command calls MerchantAPI's prod stage as the merchant (`X-Merchant-Id`), so it shows exactly
what the merchant sees, refusals included: a merchant that does not own the account gets 403, and
so does this command. `--all` follows the cursors to the end of the list; without it one page is
shown and the next cursor printed. Amounts are minor units, as the API answers them.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from common import console_cli

LISTS = {
    "payouts": ("payouts", [("payout_ref", "payout", 26), ("posted_at", "posted", 21), ("run_id", "run", 22),
                            ("amount", "amount", 12), ("currency", "cur", 4), ("returned", "returned", 0)]),
    "refunds": ("refunds", [("refund_ref", "refund", 26), ("posted_at", "posted", 21), ("capture_ref", "capture", 26),
                            ("amount", "amount", 10), ("fee_returned", "fee back", 9), ("currency", "cur", 0)]),
    "disputes": ("disputes", [("dispute_id", "dispute", 24), ("capture_ref", "capture", 26), ("status", "status", 7),
                              ("amount", "amount", 10), ("held", "held", 10), ("fee", "fee", 7), ("updated_at", "updated", 0)]),
    "statements": ("statements", [("date", "date", 11), ("renderings", "builds", 7), ("json_key", "json", 0)]),
}


def _shared():
    name = "ledgerctl_plugins._webhooks"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("_webhooks.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    shared = sys.modules[name]
    shared.use()
    return shared


def _failed(status: int, answer: dict) -> int:
    print(f"MerchantAPI: {status} {answer.get('error', '')}: {answer.get('detail', '')}".rstrip(": "), file=sys.stderr)
    return 1


def cmd_accounts(args) -> int:
    status, answer = _shared().merchant_api(args.merchant, "/accounts")
    if status != 200:
        return _failed(status, answer)

    def table(answer):
        print(f"{answer['merchant_id']} ({answer.get('name', '')}), {answer.get('status')}, {answer.get('timezone')}")
        console_cli.columns(answer["accounts"], [("account_id", "account", 22), ("currency", "cur", 4),
                                                 ("opened_at", "opened", 12), ("status", "status", 0)])
    console_cli.emit(args, answer, table)
    return 0


def cmd_list(kind: str):
    key, spec = LISTS[kind]

    def run(args) -> int:
        shared = _shared()
        query = {"since": getattr(args, "since", None), "until": getattr(args, "until", None),
                 "status": getattr(args, "status", None), "limit": args.limit}
        items, answer, cursor = [], {}, args.cursor
        while True:
            status, answer = shared.merchant_api(args.merchant, f"/accounts/{args.account}/{kind}", dict(query, cursor=cursor))
            if status != 200:
                return _failed(status, answer)
            items += answer.get(key) or []
            cursor = answer.get("next_cursor")
            if not args.all or not cursor:
                break
        out = dict(answer, **{key: items})
        if args.all:
            out["next_cursor"] = None

        def table(out):
            if out.get("enabled") is False:
                print(f"no {kind} on this platform (the dashboard shows the list as not available)")
                return
            console_cli.columns(out[key], spec)
            print(f"{len(out[key])} {kind}" + (f"; next page: --cursor {out['next_cursor']}" if out.get("next_cursor") else ""))
        console_cli.emit(args, out, table)
        return 0
    return run


def register(sub) -> None:
    p = sub.add_parser("portal", help="what a merchant's dashboard shows (MerchantAPI, as the merchant)")
    commands = p.add_subparsers(dest="portal_command", required=True)
    c = commands.add_parser("accounts", help="the merchant's accounts")
    c.add_argument("--merchant", required=True)
    console_cli.add_json(c)
    c.set_defaults(run=lambda args: console_cli.run(cmd_accounts, args))
    for kind in LISTS:
        c = commands.add_parser(kind, help=f"the account's {kind}, newest first")
        c.add_argument("--merchant", required=True)
        c.add_argument("--account", required=True)
        if kind == "disputes":
            c.add_argument("--status", choices=("open", "won", "lost"))
        else:
            c.add_argument("--since", help="YYYY-MM-DD")
            c.add_argument("--until", help="YYYY-MM-DD")
        c.add_argument("--limit", type=int, default=50)
        c.add_argument("--all", action="store_true", help="every page")
        c.add_argument("--cursor", help="start at this page (the next_cursor of the page before)")
        console_cli.add_json(c)
        c.set_defaults(run=lambda args, kind=kind: console_cli.run(cmd_list(kind), args))
