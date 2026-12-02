#!/usr/bin/env python3
"""Load the seed library into the environment (what the `seed` component does on deploy).

    tools/seed.py

Safe to repeat: the seeder changes nothing once the seed tenants exist.
"""

from __future__ import annotations

import json
import sys

from _client import aws


def main() -> int:
    response = aws.client("lambda").invoke(FunctionName="mv-seed", Payload=b"{}")
    print(json.dumps(json.loads(response["Payload"].read() or b"null"), indent=1))
    return 1 if response.get("FunctionError") else 0


if __name__ == "__main__":
    sys.exit(main())
