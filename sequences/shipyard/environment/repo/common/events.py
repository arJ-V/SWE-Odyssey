"""Publishing platform events to the sy-events bus.

Every event has a contract in contracts/events/<DetailType>.v<N>.json and is checked against it
before it is sent; the contract version travels in the detail as `schema_version`.
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path

from common import aws, schema

SOURCE = "shipyard.pipeline"
CONTRACTS = Path(__file__).resolve().parents[1] / "contracts" / "events"


class EventError(Exception):
    """An event was refused: by its contract, or by the bus."""


def contract(detail_type: str, version: int) -> dict:
    path = CONTRACTS / f"{detail_type}.v{version}.json"
    if not path.is_file():
        raise EventError(f"no contract {path.name} for {detail_type}")
    return json.loads(path.read_text())


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def publish(bus: str, detail_type: str, detail: dict, *, version: int = 1) -> dict:
    """Validate and send one event; returns the detail as sent."""
    detail = {**detail, "schema_version": version, "at": detail.get("at") or now()}
    found = schema.problems(contract(detail_type, version), detail)
    if found:
        raise EventError(f"{detail_type} v{version}: " + "; ".join(found))
    response = aws.client("events").put_events(Entries=[{
        "EventBusName": bus, "Source": SOURCE, "DetailType": detail_type, "Detail": json.dumps(detail)}])
    # PutEvents answers 200 even when it refuses an entry
    if response.get("FailedEntryCount"):
        entry = response["Entries"][0]
        raise EventError(f"{detail_type} was not accepted by {bus}: {entry.get('ErrorCode')} {entry.get('ErrorMessage')}")
    return detail
