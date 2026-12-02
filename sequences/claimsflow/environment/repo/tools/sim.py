#!/usr/bin/env python3
"""Settings of the two simulators: the fraud vendor and the bank (docs/runbooks/simulators.md).

    sim.py fraud set POLICY_ID RISK          the vendor's risk for a policy holder, 0 to 1 (e.g. 0.42)
    sim.py fraud clear POLICY_ID
    sim.py bank show ACCOUNT
    sim.py bank close ACCOUNT | open ACCOUNT          a closed account refuses every transfer
    sim.py bank latency ACCOUNT MILLISECONDS          how long the bank takes to answer for this account
    sim.py bank hang ACCOUNT [--calls N] [--seconds S]   the next N calls execute, then hang S seconds
    sim.py bank transfers [--reference TEXT]          the bank's ledger (optionally: references starting with TEXT)
"""

from __future__ import annotations

import argparse
import sys
from decimal import Decimal

import _client
from common import config, db


def _put(table: str, key: dict, **attributes) -> None:
    row = dict(db.get(table, key) or key, **attributes)
    config.client("dynamodb").put_item(TableName=table, Item=db.to_item(row))
    _client.show(row)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="sim", required=True)
    fraud = sub.add_parser("fraud").add_subparsers(dest="cmd", required=True)
    p = fraud.add_parser("set")
    p.add_argument("policy_id")
    p.add_argument("risk", type=Decimal)
    fraud.add_parser("clear").add_argument("policy_id")
    bank = sub.add_parser("bank").add_subparsers(dest="cmd", required=True)
    for name in ("show", "close", "open"):
        bank.add_parser(name).add_argument("account")
    p = bank.add_parser("latency")
    p.add_argument("account")
    p.add_argument("milliseconds", type=int)
    p = bank.add_parser("hang")
    p.add_argument("account")
    p.add_argument("--calls", type=int, default=1)
    p.add_argument("--seconds", type=int, default=60)
    bank.add_parser("transfers").add_argument("--reference", default="")
    args = parser.parse_args(argv)

    if args.sim == "fraud":
        key = {"policy_id": args.policy_id}
        if args.cmd == "set":
            if not 0 <= args.risk <= 1:
                parser.error("risk is between 0 and 1")
            _put(config.SIM_FRAUD_SIGNALS_TABLE, key, risk=args.risk)
        else:
            config.client("dynamodb").delete_item(TableName=config.SIM_FRAUD_SIGNALS_TABLE, Key=db.to_item(key))
        return 0
    if args.cmd == "transfers":
        rows = [r for r in db.scan(config.BANK_TRANSFERS_TABLE) if str(r.get("reference", "")).startswith(args.reference)]
        _client.show(sorted(rows, key=lambda r: r["created_at"]))
        return 0
    key = {"account": args.account}
    if args.cmd == "show":
        _client.show(db.get(config.SIM_BANK_ACCOUNTS_TABLE, key) or key)
    elif args.cmd in ("close", "open"):
        _put(config.SIM_BANK_ACCOUNTS_TABLE, key, status="closed" if args.cmd == "close" else "open")
    elif args.cmd == "latency":
        _put(config.SIM_BANK_ACCOUNTS_TABLE, key, latency_ms=args.milliseconds)
    elif args.cmd == "hang":
        _put(config.SIM_BANK_ACCOUNTS_TABLE, key, hang_calls=args.calls, hang_seconds=args.seconds)
    return 0


if __name__ == "__main__":
    sys.exit(main())
