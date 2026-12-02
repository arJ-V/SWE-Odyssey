"""Publishing to ledger-bus (ADR-0004).

Every detail-type has JSON Schemas in contracts/events/<detail-type>/v<N>.json and an entry in
contracts/events/catalog.yaml. publish() stamps the detail with the catalog's current version,
validates it against that version's schema and only then sends it; a detail that does not
conform is never sent. Consumers read events with parse(), which accepts the current and the
previous version.
"""

from __future__ import annotations

import json

from common import aws, registry, schema, settings


class EventError(RuntimeError):
    pass


class EventRejected(EventError):
    """The detail does not conform to its schema, or the detail-type is not in the catalog."""


class PublishFailed(EventError):
    """EventBridge did not accept the event."""


def catalog() -> dict:
    return registry.load_yaml("events/catalog.yaml")["events"]


def current_version(detail_type: str) -> int:
    entry = catalog().get(detail_type)
    if not entry:
        raise EventRejected(f"detail-type {detail_type!r} is not in the event catalog")
    return int(entry["current"])


def schema_for(detail_type: str, version: int) -> dict:
    return registry.load_json(f"events/{detail_type}/v{version}.json")


def build(detail_type: str, detail: dict) -> dict:
    """The detail as it will be published: stamped with the current version and validated."""
    version = current_version(detail_type)
    body = dict(detail, version=version)
    errors = schema.validate(body, schema_for(detail_type, version))
    if errors:
        raise EventRejected(f"{detail_type} v{version}: {'; '.join(errors)}")
    return body


def publish(detail_type: str, detail: dict) -> dict:
    """Validate and send one event. Returns the detail that was sent."""
    body = build(detail_type, detail)
    response = aws.client("events").put_events(Entries=[{
        "Source": settings.EVENT_SOURCE,
        "DetailType": detail_type,
        "Detail": json.dumps(body, separators=(",", ":"), sort_keys=True),
        "EventBusName": settings.EVENT_BUS,
    }])
    # PutEvents answers 200 even when it did not take the entry.
    if response.get("FailedEntryCount"):
        entry = (response.get("Entries") or [{}])[0]
        raise PublishFailed(f"{detail_type}: {entry.get('ErrorCode')}: {entry.get('ErrorMessage')}")
    return body


def parse(detail_type: str, detail: dict) -> dict:
    """Validate a received detail. Accepts the catalog's current version and the one before it."""
    current = current_version(detail_type)
    version = detail.get("version")
    if version not in (current, current - 1) or not isinstance(version, int) or version < 1:
        raise EventRejected(f"{detail_type}: version {version!r} is not supported (current is {current})")
    errors = schema.validate(detail, schema_for(detail_type, version))
    if errors:
        raise EventRejected(f"{detail_type} v{version}: {'; '.join(errors)}")
    return detail
