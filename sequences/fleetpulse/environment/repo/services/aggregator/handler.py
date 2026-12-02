"""fp-aggregator: consumes the telemetry stream and keeps the per-minute aggregates (readings_1m)."""

from __future__ import annotations

import base64
import json

import minute_store
import publisher
from common import log


def handler(event, context):
    points, applied = [], 0
    for record in event.get("Records", []):
        data = record["kinesis"]
        try:
            reading = json.loads(base64.b64decode(data["data"]))
            reading["device_id"], reading["metrics"]
        except (ValueError, KeyError, TypeError):
            log.event("aggregator.skipped", sequence=data.get("sequenceNumber"))
            continue
        applied += minute_store.apply(reading, data["approximateArrivalTimestamp"])
        points += publisher.datapoints(reading)
    publisher.flush(points)
    log.event("aggregator.batch", records=len(event.get("Records", [])), applied=applied, published=len(points))
    return {"records": len(event.get("Records", [])), "applied": applied}
