"""Publishing to the claims event bus."""

from __future__ import annotations

import json

from common import config


def publish(detail_type: str, detail: dict) -> None:
    out = config.client("events").put_events(Entries=[{
        "EventBusName": config.BUS, "Source": config.EVENT_SOURCE, "DetailType": detail_type,
        "Detail": json.dumps(detail, default=str)}])
    if out.get("FailedEntryCount"):
        raise RuntimeError(f"event {detail_type} was not accepted: {out['Entries']}")
