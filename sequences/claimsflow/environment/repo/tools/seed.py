#!/usr/bin/env python3
"""Seed data through cf-seed (the deploy runs the first form by itself).

    seed.py                                   seed an empty environment; does nothing the second time
    seed.py policy POLICY_ID --line LINE --limit NAME=VALUE [--limit ...]
                  [--start-date YYYY-MM-DD] [--bank-account ACC-...] [--holder NAME]
                                              add (or replace) one policy, for trying things out
"""

from __future__ import annotations

import argparse
import sys

import _client


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd")
    p = sub.add_parser("policy")
    p.add_argument("policy_id")
    p.add_argument("--line", required=True)
    p.add_argument("--limit", action="append", default=[], metavar="NAME=VALUE")
    p.add_argument("--start-date")
    p.add_argument("--bank-account")
    p.add_argument("--holder")
    args = parser.parse_args(argv)
    if args.cmd != "policy":
        _client.show(_client.invoke("cf-seed", {}))
        return 0
    policy = {"policy_id": args.policy_id, "line": args.line,
              "limits": dict(pair.split("=", 1) for pair in args.limit)}
    for key in ("start_date", "bank_account", "holder"):
        if getattr(args, key):
            policy[key] = getattr(args, key)
    answer = _client.invoke("cf-seed", {"action": "policy", "policy": policy})
    _client.show(answer)
    return 0 if answer.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
