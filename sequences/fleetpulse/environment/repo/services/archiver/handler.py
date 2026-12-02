"""fp-archiver: consumes the telemetry stream and hands every reading to the delivery stream
telemetry-archive, which writes them to s3://fp-archive/raw/ (docs/adr/0007-archive-layout.md)."""

from __future__ import annotations

import base64
import json
import os

import encoding
from common import aws, log

DELIVERY_STREAM = os.environ.get("ARCHIVE_DELIVERY_STREAM", "telemetry-archive")
MAX_BATCH = 500


def handler(event, context):
    readings = []
    for record in event.get("Records", []):
        try:
            readings.append(json.loads(base64.b64decode(record["kinesis"]["data"])))
        except ValueError:
            log.event("archiver.skipped", sequence=record["kinesis"].get("sequenceNumber"))
    for start in range(0, len(readings), MAX_BATCH):
        chunk = readings[start:start + MAX_BATCH]
        result = aws.client("firehose").put_record_batch(
            DeliveryStreamName=DELIVERY_STREAM, Records=[{"Data": encoding.encode(reading)} for reading in chunk])
        if result.get("FailedPutCount"):
            raise RuntimeError(f"{result['FailedPutCount']} of {len(chunk)} records were not accepted by {DELIVERY_STREAM}")
    log.event("archiver.batch", records=len(readings))
    return {"archived": len(readings)}
