"""fp-ingest: POST /telemetry on IngestAPI. Validates a batch of readings and writes them to the stream.

Request:  {"readings": [{"device_id": "dev-0007", "ts": 1764054000, "metrics": {"temperature_c": 21.5}}, ...]}
Contract: docs/api/ingest.md
"""

from __future__ import annotations

import time

import validation
from common import config, http, log, stream


def handler(event, context):
    body = http.json_body(event)
    if not isinstance(body, dict) or not isinstance(body.get("readings"), list):
        return http.response(400, {"error": "malformed_request"})
    readings = body["readings"]
    limit = config.setting_int("max_batch", 500)
    if len(readings) > limit:
        return http.response(400, {"error": "too_many_readings", "limit": limit})

    now = time.time()
    records = []
    for index, reading in enumerate(readings):
        reason = validation.check(reading, now)
        if reason:
            return http.response(400, {"error": "invalid_reading", "index": index, "reason": reason})
        records.append(validation.to_record(reading, now))

    stream.put_readings(records)
    log.event("ingest", readings=len(records))
    return http.response(202, {"queued": len(records)})
