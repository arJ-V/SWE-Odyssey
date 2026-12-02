"""pg-tracking: the tracking API behind REST API `TrackingAPI`.

    GET /parcels/{id}         the parcel's status and history
    GET /parcels/{id}/poll    the old integration's compact answer (legacy_poll.py)
"""

from __future__ import annotations

import json
from pathlib import Path

import legacy_poll
from common import yamlite
from model.entities import FacilityTrail, ParcelEvent, ParcelState

PRESENTATION = (yamlite.load_file(Path(__file__).resolve().with_name("presentation.yaml")) or {}).get("statuses") or {}


def handler(event, context):
    resource = event.get("resource") or ""
    parameters = event.get("pathParameters") or {}
    if resource == "/parcels/{id}":
        return get_parcel(parameters.get("id", ""))
    if resource == "/parcels/{id}/poll":
        return legacy_poll.get(parameters.get("id", ""))
    return respond(404, {"error": "not_found"})


def respond(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def label(status: str) -> str:
    return (PRESENTATION.get(status) or {}).get("label", status)


def arrival(event: dict) -> int:
    return int(event["ingest_seq"])


def get_parcel(parcel_id: str) -> dict:
    state = ParcelState.get(parcel_id)
    if state is None:
        return respond(404, {"error": "not_found", "parcel_id": parcel_id})
    events = sorted(ParcelEvent.history(parcel_id), key=arrival)
    trail = FacilityTrail.get(parcel_id) or {}
    return respond(200, {
        "parcel_id": parcel_id,
        "status": state["status"],
        "status_label": label(state["status"]),
        "route_id": state.get("route_id"),
        "updated_at": state["last_event_at"],
        "facilities": sorted(trail.get("facilities") or []),
        "history": [{"type": e["type"], "label": label(e["status"]), "occurred_at": e["occurred_at"],
                     "source": e["source"], "seq": e["seq"]} for e in events],
    })
