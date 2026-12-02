#!/usr/bin/env python3
"""Show how many jobs wait in a tenant's queues, taken from the tenant's record.

    tools/queue_depth.py TENANT_ID
"""

from __future__ import annotations

import sys

import _api
from common import aws


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    status, tenant = _api.call("GET", f"/tenants/{sys.argv[1]}")
    if status != 200:
        print(f"GET /tenants/{sys.argv[1]} -> {status}", file=sys.stderr)
        return 1
    queue = (tenant.get("resources") or {}).get("queue") or {}
    for label in ("url", "dlq_url"):
        if label not in queue:
            continue
        attributes = aws.client("sqs").get_queue_attributes(
            QueueUrl=queue[label], AttributeNames=["ApproximateNumberOfMessages",
                                                   "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
        print(f"{queue[label].rsplit('/', 1)[-1]:40} waiting {attributes['ApproximateNumberOfMessages']:>4}  "
              f"in flight {attributes['ApproximateNumberOfMessagesNotVisible']:>4}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
