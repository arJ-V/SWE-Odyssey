#!/usr/bin/env python3
"""Add a device to the registry (through fp-seeder, which owns the registry writes).

    tools/register_device.py dev-0100 --model tk-200 [--site site-03] [--status active]

A device is registered as a standby unit unless --status active is given. An active device gets
its alarms the next time the alert rules are compiled (`fleetctl deploy alerts`).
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
    parser.add_argument("device_id")
    parser.add_argument("--model", required=True)
    parser.add_argument("--site", default="unassigned")
    parser.add_argument("--status", choices=("active", "standby"), default="standby")
    args = parser.parse_args(argv)
    payload = {"action": "register", "devices": [{"device_id": args.device_id, "model": args.model, "site": args.site, "status": args.status}]}
    response = aws.invoker().invoke(FunctionName="fp-seeder", Payload=json.dumps(payload).encode())
    print(response["Payload"].read().decode())
    return 1 if response.get("FunctionError") else 0


if __name__ == "__main__":
    sys.exit(main())
