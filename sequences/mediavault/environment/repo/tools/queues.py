#!/usr/bin/env python3
"""Show how many messages wait in the ingest queues, and peek at the dead-letter queue.

    tools/queues.py            depths of ingest-queue and ingest-dlq
    tools/queues.py --peek 5   also print up to 5 dead-lettered events (they stay in the queue)
"""

from __future__ import annotations

import argparse
import json
import sys

from _client import aws, config


def depth(name: str) -> dict:
    attributes = aws.client("sqs").get_queue_attributes(
        QueueUrl=aws.queue_url(name),
        AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
    return {"waiting": int(attributes["ApproximateNumberOfMessages"]),
            "in_flight": int(attributes["ApproximateNumberOfMessagesNotVisible"])}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--peek", type=int, default=0, metavar="N")
    args = parser.parse_args()
    report = {name: depth(name) for name in (config.INGEST_QUEUE, config.INGEST_DLQ)}
    if args.peek:
        messages = aws.client("sqs").receive_message(
            QueueUrl=aws.queue_url(config.INGEST_DLQ), MaxNumberOfMessages=min(args.peek, 10),
            VisibilityTimeout=0).get("Messages", [])
        report["dead_letters"] = [
            [{"event": r.get("eventName"), "key": r["s3"]["object"]["key"]} for r in json.loads(m["Body"]).get("Records", [])]
            for m in messages]
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
