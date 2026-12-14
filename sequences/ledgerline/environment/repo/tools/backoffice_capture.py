#!/usr/bin/env python3
"""Record a capture taken by the back office (phone orders, manual corrections of a failed checkout).

    python3 tools/backoffice_capture.py --merchant mer-devshop --account devshop-main \\
        --amount 129.00 --payer card_771204318 --reference BO-2026-0117

--amount is a decimal amount; --reference is finance's reference for the capture, from its
adjustment sheet. The capture is posted through POST /capture-sync, which answers when the
entries are in the ledger. Prints the capture reference as JSON and exits 0 when the capture is
posted.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import api_client, money


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--merchant", required=True)
    parser.add_argument("--account", required=True, help="merchant account id")
    parser.add_argument("--amount", required=True, help="decimal amount, for example 129.00")
    parser.add_argument("--payer", required=True, help="payer reference")
    parser.add_argument("--reference", required=True, help="back-office case number")
    args = parser.parse_args(argv)

    status, body = api_client.post("/capture-sync", {
        "merchant_id": args.merchant,
        "account_id": args.account,
        "amount": money.parse_major(args.amount),
        "payer_ref": args.payer,
        "reference": args.reference,
    })
    if status != 200:
        print(json.dumps({"status": "failed", "http_status": status, "response": body}))
        return 1
    print(json.dumps({"status": "posted", "capture_ref": body["capture_ref"], "reference": args.reference}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
