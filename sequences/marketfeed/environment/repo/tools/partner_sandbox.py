#!/usr/bin/env python3
"""The partner sandbox's switches and its record of deliveries.

    python3 tools/partner_sandbox.py down PARTNER       the partner's endpoint answers 503
    python3 tools/partner_sandbox.py up PARTNER         it accepts deliveries again
    python3 tools/partner_sandbox.py deliveries PARTNER [--last N]

See docs/runbooks/partner-sandbox.md.
"""

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from boto3.dynamodb.conditions import Key  # noqa: E402

from common import clients, config  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["down", "up", "deliveries"])
    parser.add_argument("partner")
    parser.add_argument("--last", type=int, default=20)
    args = parser.parse_args()
    if args.action in ("down", "up"):
        clients.table(config.SETTINGS).put_item(Item={"name": f"sandbox:{args.partner}", "down": args.action == "down"})
        print(f"{args.partner}: {args.action}")
        return 0
    page = clients.table("sandbox_deliveries").query(KeyConditionExpression=Key("partner_id").eq(args.partner),
                                                     ScanIndexForward=False, Limit=args.last)
    for item in reversed(page["Items"]):
        print(item["received"], json.dumps(json.loads(item["event"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
