"""mv-notify: forwards storage events for the ingest bucket to ingest-queue.

The bucket notifies this function; it sends each event on unchanged in the storage service's own
wire format, in which an object key is form-encoded (docs/adr/0007-storage-event-relay.md).
Consumers other than the probe read the same queue format, so it is a contract.
"""

from __future__ import annotations

import json
import os
from urllib.parse import quote_plus, unquote

from common import aws, config

QUEUE = os.environ.get("INGEST_QUEUE", config.INGEST_QUEUE)


def wire_key(key: str) -> str:
    return quote_plus(unquote(key), safe="/")


def handler(event, context):
    records = [record for record in event.get("Records", []) if record.get("eventSource") == "aws:s3"]
    for record in records:
        record["s3"]["object"]["key"] = wire_key(record["s3"]["object"]["key"])
    if records:
        aws.client("sqs").send_message(QueueUrl=aws.queue_url(QUEUE), MessageBody=json.dumps({"Records": records}))
    return {"forwarded": len(records)}
