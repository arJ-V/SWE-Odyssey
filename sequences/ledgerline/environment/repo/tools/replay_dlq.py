#!/usr/bin/env python3
"""Send the posting requests in ledger-dlq.fifo back to ledger.fifo.

    python3 tools/replay_dlq.py [--max N] [--dry-run]

A request lands in the dead-letter queue after ll-poster failed on it three times. Once the
cause is fixed, this puts the requests back on the posting queue, in the order they are read,
and removes them from the dead-letter queue. A replayed request is sent under a new client
reference (the original with `-replay-<n>` appended), so that the poster takes it as new work
rather than as a repeat of the attempt that failed. Prints one JSON line per request and a
summary.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import aws, settings


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--max", type=int, default=500, help="replay at most this many requests")
    parser.add_argument("--dry-run", action="store_true", help="list the requests, change nothing")
    args = parser.parse_args(argv)

    sqs = aws.client("sqs")
    source = settings.queue_url(settings.POSTING_DLQ)
    target = settings.queue_url(settings.POSTING_QUEUE)
    replayed = 0
    while replayed < args.max:
        messages = sqs.receive_message(QueueUrl=source, MaxNumberOfMessages=10, WaitTimeSeconds=1,
                                       VisibilityTimeout=0 if args.dry_run else 30).get("Messages", [])
        if not messages:
            break
        for message in messages:
            replayed += 1
            request = json.loads(message["Body"])
            original = request["client_ref"]
            if args.dry_run:
                print(json.dumps({"would_replay": request["txn_ref"], "client_ref": original}))
                continue
            request["client_ref"] = f"{original}-replay-{replayed}"
            sqs.send_message(QueueUrl=target, MessageBody=json.dumps(request, separators=(",", ":"), sort_keys=True),
                             MessageGroupId=request["account_id"], MessageDeduplicationId=f"replay-{uuid.uuid4().hex}")
            sqs.delete_message(QueueUrl=source, ReceiptHandle=message["ReceiptHandle"])
            print(json.dumps({"replayed": request["txn_ref"], "client_ref": request["client_ref"]}))
        if args.dry_run:
            break
    print(json.dumps({"summary": "dry run" if args.dry_run else "replayed", "requests": replayed}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
