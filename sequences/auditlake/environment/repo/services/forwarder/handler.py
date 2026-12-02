"""al-forwarder: audit lines from the services' log groups become events on the audit stream.

Subscribed to every `/auditlake/<service>` log group (deploy/components/log_forwarder.py). A
delivery carries the log events of one stream; lines that start with "AUDIT " hold one event each
(common/audit.py:log), everything else in the group is ordinary logging and is skipped.
"""

import base64
import json
import uuid

from common import config

PREFIX = "AUDIT "


def decode(event) -> dict:
    return json.loads(base64.b64decode(event["awslogs"]["data"]))


def handle(event, context):
    try:
        payload = decode(event)
    except Exception as exc:  # noqa: BLE001 - a delivery we cannot read must not be retried forever
        print(f"skipping a delivery that could not be read: {exc!r}")
        return {"forwarded": 0}
    if payload.get("messageType") != "DATA_MESSAGE":
        raise ValueError(f"unexpected delivery of type {payload.get('messageType')}")
    records = []
    for log_event in payload.get("logEvents", []):
        message = log_event.get("message", "")
        if not message.startswith(PREFIX):
            continue
        audit_event = json.loads(message[len(PREFIX):])
        audit_event["id"] = "evt_" + uuid.uuid4().hex[:24]
        records.append({"Data": json.dumps(audit_event, sort_keys=True).encode("utf-8"),
                        "PartitionKey": audit_event["tenant"]})
    for start in range(0, len(records), 500):
        config.client("kinesis").put_records(StreamName=config.STREAM, Records=records[start:start + 500])
    return {"forwarded": len(records)}
