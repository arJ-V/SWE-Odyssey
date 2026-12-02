#!/usr/bin/env python3
"""Load the seed catalogue into this account (80 products, 240 price rows, the cache).

    python3 tools/seed.py [--force]

The catalogue tables are written by mf-dataops, not by operators; this script invokes it. An
account that is already seeded is left alone unless --force is given.
"""

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import clients, config  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--force", action="store_true", help="write the catalogue again over what is there")
    args = parser.parse_args()
    response = clients.client("lambda").invoke(FunctionName=config.FN_DATAOPS,
                                               Payload=json.dumps({"op": "seed", "force": args.force}).encode())
    body = response["Payload"].read().decode()
    print(body)
    return 1 if response.get("FunctionError") else 0


if __name__ == "__main__":
    sys.exit(main())
