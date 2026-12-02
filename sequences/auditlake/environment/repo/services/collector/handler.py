"""al-collector: reads batches from the audit stream and writes them to the lake.

The event source mapping on `audit-stream` invokes it with up to 500 records. The work is in
common/ingest.py; this module only unpacks the stream's envelope.
"""

import base64
import json

from common import ingest


def unpack(event) -> tuple[str, list[dict]]:
    records, shard = [], "shardId-000000000000"
    for record in event.get("Records", []):
        shard = record.get("eventID", shard).split(":")[0]
        body = record["kinesis"]
        try:
            audit_event = json.loads(base64.b64decode(body["data"]))
        except ValueError:
            audit_event = {"raw": body["data"]}
        records.append({"seq": body["sequenceNumber"], "arrival": float(body["approximateArrivalTimestamp"]),
                        "event": audit_event})
    return shard, records


def handle(event, context):
    shard, records = unpack(event)
    if not records:
        return {"records": 0, "quarantined": 0, "parts": []}
    summary = ingest.process(records, shard=shard)
    print(json.dumps({"collector": summary}))
    return summary
