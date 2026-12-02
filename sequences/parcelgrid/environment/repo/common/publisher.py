"""Publishes status messages to the parcel-status topic.

A status message is an envelope of type `status`; its payload says which parcel event happened
(`event`) and the parcel's status after it. Everything that tells the outside world about a
parcel goes through publish_status(), so the topic has one message shape.
"""

from __future__ import annotations

import json

from common import aws, envelope, log, names

SOURCE = "parcelgrid"
VERSION = 1


def status_message(*, parcel_id: str, event: str, status: str, legacy_status: str | None, occurred_at,
                   route_id: str | None, detail: dict | None = None) -> dict:
    payload = {"event": event, "status": status, "route_id": route_id or "", "detail": detail or {}}
    if legacy_status is not None:
        payload["legacy_status"] = legacy_status
    return envelope.build("status", VERSION, parcel_id=parcel_id, occurred_at=occurred_at, source=SOURCE,
                          payload=payload)


def publish_status(**fields) -> str:
    message = status_message(**fields)
    response = aws.client("sns").publish(TopicArn=names.topic_arn(), Message=json.dumps(message, sort_keys=True))
    log.info("status published", parcel_id=message["parcel_id"], event=message["payload"]["event"],
             message_id=response["MessageId"])
    return response["MessageId"]
