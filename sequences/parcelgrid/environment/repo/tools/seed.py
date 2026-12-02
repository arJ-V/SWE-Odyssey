#!/usr/bin/env python3
"""Bulk loads, through pg-seeder (docs/runbooks/bulk-load.md).

    tools/seed.py                                   load the reference data set (skipped when present)
    tools/seed.py --route RT-200 --count 40 [--status out_for_delivery] [--prefix DEPOT7]
                                                    load parcels for a route that is being onboarded

A bulk load writes items with origin `bulk`; finish it with `gridctl rebuild <name>` for every
projection (the seed component does both for the reference data set).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import aws, names  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--route")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--status", default="out_for_delivery")
    parser.add_argument("--prefix", help="parcel id prefix (default: BL<clock>)")
    args = parser.parse_args(argv)
    request = {"action": "load"}
    if args.route:
        request = {"action": "load_route", "route_id": args.route, "count": args.count, "status": args.status}
        if args.prefix:
            request["prefix"] = args.prefix
    response = aws.client("lambda", read_timeout=320).invoke(FunctionName=names.SEEDER, Payload=json.dumps(request).encode())
    body = response["Payload"].read().decode()
    print(body)
    return 1 if response.get("FunctionError") else 0


if __name__ == "__main__":
    sys.exit(main())
