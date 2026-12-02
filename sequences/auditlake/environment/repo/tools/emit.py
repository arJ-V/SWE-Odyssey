#!/usr/bin/env python3
"""Have one of the sample services perform an action, so that it emits its audit event.

    tools/emit.py svc-accounts login tenant=t-acme email=dana.whitlock@acme-freight.example ip=203.0.113.10
    tools/emit.py svc-billing refund tenant=t-acme invoice_id=inv-1 amount_minor=500 currency=EUR \\
        approved_by=milo.okafor@acme-freight.example at=2026-03-01T09:30:00Z
    tools/emit.py svc-admin grant_role tenant=t-acme actor_email=a@x.example target_email=b@x.example role=auditor --count 5

The services and their actions are described at the top of services/svc_*/handler.py. `at` is the
time the action happened; without it the event carries the current time.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import config  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("service", choices=("svc-accounts", "svc-billing", "svc-admin"))
    parser.add_argument("action")
    parser.add_argument("parameter", nargs="*", metavar="key=value")
    parser.add_argument("--count", type=int, default=1, help="perform the action this many times")
    args = parser.parse_args()
    payload = {"action": args.action, **dict(item.split("=", 1) for item in args.parameter)}
    for _ in range(args.count):
        response = config.client("lambda").invoke(FunctionName=args.service, Payload=json.dumps(payload).encode())
        body = response["Payload"].read().decode()
        if response.get("FunctionError"):
            print(f"{args.service} failed: {body[:1500]}", file=sys.stderr)
            return 1
    print(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
