"""ledgerctl accounts: a merchant's merchant accounts (docs/runbooks/console-accounts.md).

    ledgerctl accounts list MERCHANT [--balances]               accounts, currency, zone, status
    ledgerctl accounts open --merchant M --account ID [--timezone ZONE] --as onboarding|sales-ops
    ledgerctl accounts close --merchant M --account ID --reason R --as finance-ops
"""

from __future__ import annotations

import datetime as dt
import json

from common import console_cli


def rows_for(merchant: dict, with_balances: bool) -> list[dict]:
    from common import accounts, console_accounts, ledger_read, settings
    rows = []
    for account in merchant.get("accounts") or []:
        account_id = account["account_id"]
        zone = settings.parameter(settings.timezone_parameter(account_id))
        row = {"account_id": account_id, "status": console_accounts.status_of(account),
               "currency": account.get("currency", ""), "opened_at": account.get("opened_at", ""),
               "opened_by": account.get("opened_by", ""), "closed_at": account.get("closed_at", ""),
               "timezone": zone or merchant.get("timezone", ""), "timezone_source": "account" if zone else "merchant"}
        if with_balances:
            row["balances"] = {role: int((ledger_read.balance_row(ledger_account) or {}).get("balance", 0))
                               for role, ledger_account in sorted(accounts.family(account_id).items())}
        rows.append(row)
    return rows


def cmd_list(args) -> int:
    from common import merchants
    merchant = merchants.get(args.merchant)
    if merchant is None:
        raise SystemExit(f"no merchant {args.merchant}")
    rows = rows_for(merchant, args.balances)

    def table(rows):
        console_cli.columns(rows, [("account_id", "account", 24), ("status", "status", 7), ("currency", "cur", 4),
                                   ("opened_at", "opened", 11), ("closed_at", "closed", 11),
                                   ("timezone_source", "zone from", 9), ("timezone", "zone", 0)])
        for row in rows:
            if "balances" in row:
                print(f"  {row['account_id']}: " + ", ".join(f"{role} {value}" for role, value in row["balances"].items()))
    console_cli.emit(args, rows, table)
    return 0


def cmd_open(args) -> int:
    body = {"merchant_id": args.merchant, "account_id": args.account}
    if args.timezone:
        body["timezone"] = args.timezone
    print(json.dumps(console_cli.job("account.open", body, args.operator), indent=1, sort_keys=True))
    return 0


def cmd_close(args) -> int:
    from common import console_accounts, ledger_read
    observed = {name: int((ledger_read.balance_row(name) or {}).get("balance", 0))
                for name in console_accounts.ledger_accounts_of(args.account)}
    body = {"merchant_id": args.merchant, "account_id": args.account, "reason": args.reason, "balances": observed,
            "observed_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    print(json.dumps(console_cli.job("account.close", body, args.operator), indent=1, sort_keys=True))
    return 0


def register(sub) -> None:
    group = sub.add_parser("accounts", help="a merchant's merchant accounts: list, open, close (console)"
                           ).add_subparsers(dest="sub", required=True)
    p = group.add_parser("list", help="the merchant accounts of a merchant, with zone and status")
    p.add_argument("merchant")
    p.add_argument("--balances", action="store_true", help="also every ledger account's balance")
    console_cli.add_json(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_list, args))
    p = group.add_parser("open", help="open another merchant account for an onboarded merchant")
    p.add_argument("--merchant", required=True)
    p.add_argument("--account", required=True, help="the new merchant account id")
    p.add_argument("--timezone", help="IANA zone of the account (sales only; default: the merchant's zone)")
    console_cli.add_team(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_open, args))
    p = group.add_parser("close", help="close a merchant account whose money is all paid out")
    p.add_argument("--merchant", required=True)
    p.add_argument("--account", required=True)
    p.add_argument("--reason", required=True)
    console_cli.add_team(p)
    p.set_defaults(run=lambda args: console_cli.run(cmd_close, args))
