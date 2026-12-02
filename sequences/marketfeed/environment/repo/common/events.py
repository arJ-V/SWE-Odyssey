"""Publishing events to the service's event bus (docs/adr/0007-event-contracts.md).

    events.publish("PriceChanged", 1, {...})

publishes one event of the given detail type whose detail follows
contracts/events/<DetailType>.v<version>.json; the publisher adds `schema_version`. Each event is
sent with its own PutEvents call: the bus delivers the entries of one call in no particular
order, and consumers of this system's events rely on getting them in the order they were
published.
"""

from __future__ import annotations

import json

from common import clients, config


class PublishError(RuntimeError):
    pass


def publish(detail_type: str, version: int, detail: dict) -> str:
    """Publish one event. Returns the event id the bus assigned. Raises PublishError if the bus
    did not accept it."""
    entry = {
        "EventBusName": config.EVENT_BUS,
        "Source": config.EVENT_SOURCE,
        "DetailType": detail_type,
        "Detail": json.dumps({"schema_version": version, **detail}, sort_keys=True),
    }
    response = clients.client("events").put_events(Entries=[entry])
    result = response["Entries"][0]
    if response.get("FailedEntryCount") or "EventId" not in result:
        raise PublishError(f"{detail_type} v{version} was not accepted: {result.get('ErrorCode')} {result.get('ErrorMessage')}")
    return result["EventId"]
