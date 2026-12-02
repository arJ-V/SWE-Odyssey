#!/usr/bin/env python3
"""Write the seed data (fleet, two days of history, archive objects) by invoking fp-seeder.

    tools/seed.py            seed once; does nothing when the account is already seeded
    tools/seed.py --force    seed again, replacing what the seed wrote
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import aws  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    response = aws.invoker().invoke(FunctionName="fp-seeder", Payload=json.dumps({"force": args.force}).encode())
    body = response["Payload"].read().decode()
    print(body)
    return 1 if response.get("FunctionError") else 0


if __name__ == "__main__":
    sys.exit(main())
