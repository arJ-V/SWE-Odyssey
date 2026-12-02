#!/usr/bin/env python3
"""Put one scanner event on the `scan-events` stream, as a scanner would.

    tools/emit_scan.py --parcel PG-900001 --type registered --route RT-101
    tools/emit_scan.py --parcel PG-900001 --type in_transit --facility HAM-H1
    tools/emit_scan.py --parcel PG-900001 --type delivered --at 2025-03-10T09:41:07Z --source handheld-7 --seq 12
    tools/emit_scan.py --parcel PG-900001 --type in_transit --facility HAM-H1 --drill fail_once
    tools/emit_scan.py --raw '{"not": "an envelope"'          # send arbitrary bytes

--at defaults to now, --source to `ops-console`, --seq to a number derived from the clock.
--payload adds JSON fields to the payload. The partition key is the parcel id (--partition-key
overrides it). Prints the shard and sequence number the stream assigned.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import aws, names  # noqa: E402


def build(args) -> dict:
    payload = {"seq": args.seq if args.seq is not None else int(time.time() * 10) % 1000000}
    if args.route:
        payload["route_id"] = args.route
    if args.facility:
        payload["facility"] = args.facility
    if args.drill:
        payload["drill"] = args.drill
    payload.update(json.loads(args.payload) if args.payload else {})
    occurred_at = args.at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"v": 1, "type": args.type, "parcel_id": args.parcel, "occurred_at": occurred_at, "source": args.source,
            "payload": payload}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--parcel")
    parser.add_argument("--type")
    parser.add_argument("--at", help="event time, ISO-8601 UTC (2025-03-10T09:41:07Z)")
    parser.add_argument("--source", default="ops-console")
    parser.add_argument("--seq", type=int)
    parser.add_argument("--route", help="payload.route_id (registered)")
    parser.add_argument("--facility", help="payload.facility (in_transit)")
    parser.add_argument("--payload", help="more payload fields, as JSON")
    parser.add_argument("--drill", choices=["fail_once"])
    parser.add_argument("--raw", help="send this text instead of an envelope")
    parser.add_argument("--partition-key")
    args = parser.parse_args(argv)
    if args.raw is None and not (args.parcel and args.type):
        parser.error("--parcel and --type are required unless --raw is given")
    data = args.raw.encode() if args.raw is not None else json.dumps(build(args), sort_keys=True).encode()
    key = args.partition_key or args.parcel or "raw"
    response = aws.client("kinesis").put_record(StreamName=names.STREAM, Data=data, PartitionKey=key)
    print(json.dumps({"shard": response["ShardId"], "sequence_number": response["SequenceNumber"],
                      "sent": data.decode(errors="replace")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
