"""The telemetry stream: Kinesis `telemetry`, partition key = device id (per-device order is kept).

A stream record is the reading as accepted by ingest:

    {"device_id": "dev-0007", "model": "tk-200", "ts": 1764054000,
     "metrics": {"temperature_c": 21.5, ...}, "received_at": 1764054002.113}

Writers reach the stream at STREAM_ENDPOINT_URL when it is set (docs/runbooks/fault-drills.md),
otherwise at the account endpoint.
"""

from __future__ import annotations

import json
import os

from common import aws

STREAM = os.environ.get("TELEMETRY_STREAM", "telemetry")
MAX_PUT = 500


def _client():
    return aws.client("kinesis", os.environ.get("STREAM_ENDPOINT_URL") or None)


def encode(record: dict) -> bytes:
    return json.dumps(record, separators=(",", ":")).encode()


def put_readings(records: list[dict]) -> None:
    """Write the records to the stream, in order."""
    for start in range(0, len(records), MAX_PUT):
        chunk = records[start:start + MAX_PUT]
        _client().put_records(StreamName=STREAM, Records=[
            {"Data": encode(record), "PartitionKey": record["device_id"]} for record in chunk])
