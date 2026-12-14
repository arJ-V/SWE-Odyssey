#!/usr/bin/env python3
"""Give a merchant account a few captures for today and build its statement (statement QA).

    python3 tools/load_statement_fixtures.py --merchant mer-devshop --account devshop-main [--count 5]

The merchant must be onboarded (bin/ledgerctl dev seed onboards the development merchants). The
captures are posted through POST /capture-sync so that they are in the ledger when the call
returns; the statement of today is then built by invoking ll-statements. Prints the statement's
object keys.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import api_client, aws, timeutil

AMOUNTS = (1250, 4999, 20000, 725, 8800, 15075, 310, 64000)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--merchant", required=True)
    parser.add_argument("--account", required=True)
    parser.add_argument("--count", type=int, default=5)
    args = parser.parse_args(argv)

    for number in range(args.count):
        status, body = api_client.post("/capture-sync", {
            "merchant_id": args.merchant,
            "account_id": args.account,
            "amount": AMOUNTS[number % len(AMOUNTS)],
            "payer_ref": f"card_fixture{number:04d}",
            "reference": f"fixture-{timeutil.epoch()}-{number}",
        })
        if status != 200:
            print(json.dumps({"status": "failed", "http_status": status, "response": body}))
            return 1
    answer = aws.client("lambda").invoke(FunctionName="ll-statements", Payload=json.dumps(
        {"account_id": args.account, "date": timeutil.utc_today().isoformat()}).encode())
    print(json.dumps({"captures": args.count, "statement": json.loads(answer["Payload"].read() or b"{}").get("objects", [])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
