#!/usr/bin/env python3
"""Show what is in the quarantine queue without removing it (docs/runbooks/quarantine.md).

    tools/quarantine_peek.py [--max 20]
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
    parser.add_argument("--max", type=int, default=20)
    args = parser.parse_args(argv)
    sqs, url, seen = aws.client("sqs"), aws.queue_url(names.QUARANTINE_QUEUE), {}
    while len(seen) < args.max:
        batch = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, VisibilityTimeout=2, WaitTimeSeconds=1).get("Messages", [])
        fresh = [m for m in batch if m["MessageId"] not in seen]
        if not fresh:
            break
        for message in fresh:
            seen[message["MessageId"]] = message["Body"]
    for message_id, body in seen.items():
        try:
            print(json.dumps({"message_id": message_id, **json.loads(body)}, sort_keys=True))
        except ValueError:
            print(json.dumps({"message_id": message_id, "body": body}))
    print(f"{len(seen)} message(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
