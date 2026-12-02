#!/usr/bin/env python3
"""Run the expiry sweep now (docs/runbooks/retention.md).

    tools/expire.py                 delete state items whose retention has passed
    tools/expire.py --now 1767225600   sweep as of that moment (epoch seconds)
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
    parser.add_argument("--now", type=int)
    args = parser.parse_args(argv)
    request = {"now": args.now} if args.now else {}
    response = aws.client("lambda", read_timeout=320).invoke(FunctionName=names.JANITOR, Payload=json.dumps(request).encode())
    print(response["Payload"].read().decode())
    return 1 if response.get("FunctionError") else 0


if __name__ == "__main__":
    sys.exit(main())
