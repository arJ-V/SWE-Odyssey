#!/usr/bin/env python3
"""Print the events that arrive on ledger-bus.

    python3 tools/tail_events.py [--detail-type EntryPosted] [--seconds 60]

Attaches a temporary queue to the bus, prints each event's detail-type and detail as one JSON
line while it listens, and removes the queue and its rule again. Each event is read the way a
consumer would read it (common/events.py: parse), and the line says whether it conformed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import aws, events, settings


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--detail-type", action="append", help="only these detail-types (repeatable)")
    parser.add_argument("--seconds", type=int, default=60)
    args = parser.parse_args(argv)

    sqs, bus = aws.client("sqs"), aws.client("events")
    name = f"tail-events-{uuid.uuid4().hex[:8]}"
    url = sqs.create_queue(QueueName=name)["QueueUrl"]
    arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    pattern = {"source": [settings.EVENT_SOURCE]}
    if args.detail_type:
        pattern["detail-type"] = args.detail_type
    bus.put_rule(Name=name, EventBusName=settings.EVENT_BUS, EventPattern=json.dumps(pattern))
    bus.put_targets(Rule=name, EventBusName=settings.EVENT_BUS, Targets=[{"Id": "tail", "Arn": arn}])
    print(f"listening on {settings.EVENT_BUS} for {args.seconds}s ...", file=sys.stderr)
    deadline = time.monotonic() + args.seconds
    try:
        while time.monotonic() < deadline:
            for message in sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=2).get("Messages", []):
                envelope = json.loads(message["Body"])
                line = {"detail-type": envelope.get("detail-type"), "detail": envelope.get("detail")}
                try:
                    events.parse(envelope.get("detail-type"), envelope.get("detail") or {})
                    line["conforms"] = True
                except events.EventError as exc:
                    line["conforms"] = False
                    line["problem"] = str(exc)
                print(json.dumps(line), flush=True)
                sqs.delete_message(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"])
    except KeyboardInterrupt:
        pass
    finally:
        bus.remove_targets(Rule=name, EventBusName=settings.EVENT_BUS, Ids=["tail"])
        bus.delete_rule(Name=name, EventBusName=settings.EVENT_BUS)
        sqs.delete_queue(QueueUrl=url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
