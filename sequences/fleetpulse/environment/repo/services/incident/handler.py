"""fp-incident: turns alarm notifications into rows of the `incidents` table.

Alarms notify the SNS topic fp-alerts; the topic feeds the queue fp-alert-events, which this
function consumes. A queue record's body is the SNS envelope; its `Message` is the alarm
notification (AlarmName, NewStateValue, StateChangeTime, Trigger, ...).

An incident row: alarm (partition key), incident_id (sort key), rule, device_id, status
("open" or "closed"), opened_at, closed_at.
"""

from __future__ import annotations

import json
import uuid

from common import aws, keys, log

ALARM_PREFIX = "fp-"


def describe(message: dict) -> tuple[str, str]:
    """(rule, device_id) of a notification: alarms are named fp-<rule>-<device_id>."""
    name = message["AlarmName"]
    dimensions = {d.get("name"): d.get("value") for d in (message.get("Trigger") or {}).get("Dimensions", [])}
    device_id = dimensions.get("DeviceId") or name.rsplit("-", 2)[-2] + "-" + name.rsplit("-", 1)[-1]
    rule = name[len(ALARM_PREFIX):-(len(device_id) + 1)] if name.endswith(f"-{device_id}") else name[len(ALARM_PREFIX):]
    return rule, device_id


def open_incident(message: dict) -> str:
    rule, device_id = describe(message)
    incident_id = uuid.uuid4().hex
    aws.client("dynamodb").put_item(TableName=keys.INCIDENT_TABLE, Item={
        "alarm": {"S": message["AlarmName"]}, "incident_id": {"S": incident_id},
        "rule": {"S": rule}, "device_id": {"S": device_id}, "status": {"S": "open"},
        "opened_at": {"S": message["StateChangeTime"]}, "reason": {"S": message.get("NewStateReason", "")}})
    return incident_id


def handler(event, context):
    opened = 0
    for record in event.get("Records", []):
        message = json.loads(json.loads(record["body"])["Message"])
        if not str(message.get("AlarmName", "")).startswith(ALARM_PREFIX):
            continue
        if message.get("NewStateValue") == "ALARM":
            incident_id = open_incident(message)
            opened += 1
            log.event("incident.opened", alarm=message["AlarmName"], incident_id=incident_id)
        else:
            log.event("incident.ignored", alarm=message["AlarmName"], state=message.get("NewStateValue"))
    return {"opened": opened}
