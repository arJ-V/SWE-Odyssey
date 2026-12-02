#!/usr/bin/env python3
"""Set or clear the drill tags of an asset (docs/runbooks/drills.md).

    tools/drill.py --asset ast-... --set mv-fail=captions
    tools/drill.py --asset ast-... --clear

The tags given replace the ones the asset's original has now.
"""

from __future__ import annotations

import argparse
import json
import sys

from _client import aws


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--asset", required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--set", action="append", metavar="TAG=VALUE")
    group.add_argument("--clear", action="store_true")
    args = parser.parse_args()
    tags = dict(pair.split("=", 1) for pair in args.set or [])
    payload = {"action": "drill", "asset_id": args.asset, "tags": tags}
    response = aws.client("lambda").invoke(FunctionName="mv-ops", Payload=json.dumps(payload).encode())
    answer = json.loads(response["Payload"].read() or b"null")
    print(json.dumps(answer, indent=1))
    return 0 if isinstance(answer, dict) and answer.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
