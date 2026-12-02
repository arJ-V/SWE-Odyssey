"""Lifecycle events on the tf-bus event bus.

Every event has a contract in contracts/events/<detail-type>.json; publish() refuses a detail
that does not match it, so consumers of tf-audit can rely on the shape.
"""

from __future__ import annotations

import json

from common import aws, config, schema
from common.log import log


def publish(detail_type: str, detail: dict) -> None:
    schema.validate(detail, schema.load(f"events/{detail_type}.json"))
    response = aws.client("events").put_events(Entries=[{
        "EventBusName": config.BUS, "Source": config.EVENT_SOURCE,
        "DetailType": detail_type, "Detail": json.dumps(detail)}])
    if response.get("FailedEntryCount"):
        raise RuntimeError(f"event {detail_type} was not accepted: {response['Entries']}")
    log("event_published", detail_type=detail_type, tenant_id=detail.get("tenant_id"))
