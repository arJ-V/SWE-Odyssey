#!/usr/bin/env python3
"""Print the lifecycle events waiting in tf-audit without removing them.

    tools/audit_tail.py [--tenant TENANT_ID]
"""

from __future__ import annotations

import argparse
import json
import sys

import _api  # noqa: F401 - puts the repository on sys.path
from common import aws, config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant")
    args = parser.parse_args()
    sqs = aws.client("sqs")
    url = f"{_api.ENDPOINT}/{aws.account_id()}/{config.AUDIT_QUEUE}"
    seen = {}
    for _ in range(40):
        messages = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, VisibilityTimeout=2,
                                       WaitTimeSeconds=0).get("Messages", [])
        fresh = [m for m in messages if m["MessageId"] not in seen]
        if not fresh:
            break
        for message in fresh:
            seen[message["MessageId"]] = json.loads(message["Body"])
    for event in sorted(seen.values(), key=lambda e: (e["detail"].get("at", 0), e["detail"].get("version", 0))):
        detail = event["detail"]
        if args.tenant and detail.get("tenant_id") != args.tenant:
            continue
        print(f"{event['time']}  {event['detail-type']}  {json.dumps(detail, sort_keys=True)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
