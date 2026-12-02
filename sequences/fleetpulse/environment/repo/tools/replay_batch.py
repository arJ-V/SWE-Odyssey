#!/usr/bin/env python3
"""Deliver records that are already on the telemetry stream to fp-aggregator again.

    tools/replay_batch.py --device dev-0007 [--last 50] [--times 1] [--first-only N]

This is what a retry of a failed batch looks like to the aggregator: the same records, with the
same shard and sequence numbers, in a new invocation (docs/runbooks/replay.md). --first-only N
sends just the first N records of the batch, as when an earlier attempt stopped part-way.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import aws  # noqa: E402

STREAM = "telemetry"


def records_of(device_id: str, last: int) -> list[dict]:
    kinesis = aws.client("kinesis")
    summary = kinesis.describe_stream_summary(StreamName=STREAM)["StreamDescriptionSummary"]
    found = []
    for shard in kinesis.list_shards(StreamName=STREAM)["Shards"]:
        iterator = kinesis.get_shard_iterator(StreamName=STREAM, ShardId=shard["ShardId"],
                                              ShardIteratorType="TRIM_HORIZON")["ShardIterator"]
        while iterator:
            page = kinesis.get_records(ShardIterator=iterator, Limit=1000)
            for record in page["Records"]:
                if record["PartitionKey"] == device_id:
                    found.append({
                        "kinesis": {"kinesisSchemaVersion": "1.0", "partitionKey": record["PartitionKey"],
                                    "sequenceNumber": record["SequenceNumber"],
                                    "data": base64.b64encode(record["Data"]).decode(),
                                    "approximateArrivalTimestamp": record["ApproximateArrivalTimestamp"].timestamp()},
                        "eventSource": "aws:kinesis", "eventVersion": "1.0",
                        "eventID": f"{shard['ShardId']}:{record['SequenceNumber']}",
                        "eventName": "aws:kinesis:record", "awsRegion": aws.REGION,
                        "eventSourceARN": summary["StreamARN"]})
            if not page["Records"] and page.get("MillisBehindLatest", 0) == 0:
                break
            iterator = page.get("NextShardIterator")
    return found[-last:]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--device", required=True)
    parser.add_argument("--last", type=int, default=50, help="replay the device's last N records (default 50)")
    parser.add_argument("--times", type=int, default=1, help="number of deliveries (default 1)")
    parser.add_argument("--first-only", type=int, metavar="N", help="deliver only the first N records of the batch")
    args = parser.parse_args(argv)
    batch = records_of(args.device, args.last)
    if args.first_only:
        batch = batch[:args.first_only]
    if not batch:
        print(f"no records of {args.device} on {STREAM}", file=sys.stderr)
        return 1
    for attempt in range(1, args.times + 1):
        response = aws.invoker().invoke(FunctionName="fp-aggregator", Payload=json.dumps({"Records": batch}).encode())
        print(f"delivery {attempt}: {len(batch)} record(s) -> {response['Payload'].read().decode()[:300]}")
        if response.get("FunctionError"):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
