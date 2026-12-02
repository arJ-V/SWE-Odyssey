"""pg-seeder: bulk loads (docs/runbooks/bulk-load.md).

    {"action": "load"}                                       the reference data set, once
    {"action": "load_route", "route_id": "RT-200", "count": 40, "status": "out_for_delivery"}
                                                             parcels for a route being onboarded

A bulk load writes history and state straight into the table with origin `bulk`. It does not go
through the stream, and the projector does not project bulk items one by one.
"""

from __future__ import annotations

import json
import time

import dataset
from common import aws, log, names
from model import entities
from model.entities import DatasetMarker, ParcelEvent, ParcelState

JOURNEYS = {
    "registered": ["registered"],
    "in_transit": ["registered", "in_transit"],
    "out_for_delivery": ["registered", "in_transit", "out_for_delivery"],
    "delivered": ["registered", "in_transit", "out_for_delivery", "delivered"],
}


def handler(event, context):
    action = (event or {}).get("action", "load")
    if action == "load":
        return load_reference()
    if action == "load_route":
        return load_route(event["route_id"], int(event.get("count", 20)), event.get("status", "out_for_delivery"),
                          prefix=event.get("prefix"))
    raise ValueError(f"unknown action {action!r}")


def items_for(route_id: str, events: list[dict], first_ingest: int) -> list[dict]:
    items = [ParcelEvent.item(event, ingest_seq=f"{first_ingest + position:012d}", origin=entities.BULK_ORIGIN)
             for position, event in enumerate(events)]
    items.append(ParcelState.bulk_item(events[-1], route_id=route_id))
    return items


def load_reference() -> dict:
    marker = DatasetMarker.get(dataset.NAME)
    if marker:
        return {"dataset": dataset.NAME, "loaded": False, "parcels": marker.get("parcels"), "events": marker.get("events")}
    started = time.monotonic()
    items, events, manifests = [], 0, {}
    for parcel_id, route_id, journey in dataset.parcels():
        items += items_for(route_id, journey, first_ingest=events + 1)
        events += len(journey)
        manifests.setdefault(route_id, []).append(parcel_id)
    entities.bulk_put(items)
    for route_id, parcel_ids in manifests.items():
        aws.client("s3").put_object(Bucket=names.LABEL_BUCKET, Key=f"manifests/{route_id}.json",
                                    Body=json.dumps({"route_id": route_id, "parcels": parcel_ids}).encode(),
                                    ContentType="application/json")
    DatasetMarker.put(dataset.NAME, parcels=dataset.PARCELS, events=events)
    log.info("reference data loaded", parcels=dataset.PARCELS, events=events, seconds=round(time.monotonic() - started, 2))
    return {"dataset": dataset.NAME, "loaded": True, "parcels": dataset.PARCELS, "events": events}


def load_route(route_id: str, count: int, status: str, prefix: str | None = None) -> dict:
    if status not in JOURNEYS:
        raise ValueError(f"status must be one of {sorted(JOURNEYS)}")
    stamp = int(time.time())
    prefix = prefix or f"BL{stamp % 100000000:08d}"
    base = dataset.START.replace(year=time.gmtime().tm_year)
    items, parcel_ids = [], []
    for number in range(1, count + 1):
        parcel_id = f"{prefix}-{number:04d}"
        journey = []
        for position, kind in enumerate(JOURNEYS[status]):
            payload = {"seq": position + 1}
            if kind == "registered":
                payload["route_id"] = route_id
            if kind == "in_transit":
                payload["facility"] = "HAM-H1"
            moment = dataset.iso(base.replace(hour=6 + position, minute=number % 60, second=number % 50))
            journey.append({"v": 1, "type": kind, "parcel_id": parcel_id, "occurred_at": moment,
                            "source": "bulk-load", "payload": payload})
        items += items_for(route_id, journey, first_ingest=stamp * 1000 + number * 10)
        parcel_ids.append(parcel_id)
    entities.bulk_put(items)
    log.info("route loaded", route_id=route_id, parcels=count, status=status)
    return {"route_id": route_id, "parcels": parcel_ids, "status": status}
