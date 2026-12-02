#!/usr/bin/env python3
"""Send the storage event for an asset's original to ingest-queue again.

    tools/replay_notification.py --asset ast-...

For uploads whose event was lost or parked in the dead-letter queue (docs/runbooks/ingest-dlq.md).
The message is what the relay would have sent for the object as it is stored now.
"""

from __future__ import annotations

import argparse
import json
import sys

from _client import aws, config
from common import assets

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "services" / "notify"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--asset", required=True)
    parser.add_argument("--event", default="ObjectCreated:Put",
                        help="event name to send (multipart uploads announce ObjectCreated:CompleteMultipartUpload)")
    args = parser.parse_args()
    asset = assets.find(args.asset)
    if asset is None:
        raise SystemExit(f"no asset {args.asset}")
    from handler import wire_key  # the relay's own encoding of an object key
    head = aws.s3().head_object(Bucket=config.INGEST_BUCKET, Key=asset["original_key"])
    record = {
        "eventVersion": "2.1", "eventSource": "aws:s3", "awsRegion": config.REGION,
        "eventName": args.event,
        "s3": {"bucket": {"name": config.INGEST_BUCKET, "arn": f"arn:aws:s3:::{config.INGEST_BUCKET}"},
               "object": {"key": wire_key(asset["original_key"]), "size": head["ContentLength"],
                          "versionId": head.get("VersionId")}},
    }
    sent = aws.client("sqs").send_message(QueueUrl=aws.queue_url(config.INGEST_QUEUE),
                                          MessageBody=json.dumps({"Records": [record]}))
    print(json.dumps({"asset_id": args.asset, "event": record["eventName"], "message_id": sent["MessageId"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
