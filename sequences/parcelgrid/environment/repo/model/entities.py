"""The entities of the `parcelgrid` table. docs/keys.md documents each key grammar.

One class per item type. A class states its keys as templates (PK_TEMPLATE, SK_TEMPLATE), its
KIND, and offers the writes the system makes on that item type:

  source   written from scanner events; the truth the rest is computed from
  derived  computed from source items by a projection (projections/registry.yaml); rebuildable
  record   something the system did once (a notice sent, a charge raised); never recomputed

Code outside model/ never calls the table's write operations itself: it calls these classes.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone

from common import params
from model import drills, status_graph, table
from model.errors import ConditionFailed

STREAM_ORIGIN = "stream"      # written from a scanner event by the enricher
BULK_ORIGIN = "bulk"          # loaded in bulk (seed data, a depot onboarding); see docs/runbooks/bulk-load.md
JANITOR = "ttl-janitor"


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parcel_pk(parcel_id: str) -> str:
    return f"PARCEL#{parcel_id}"


class ParcelEvent:
    """One scanner event, kept for ever. A parcel's history is its EVT# items in sort-key order."""

    ENTITY = "event"
    KIND = "source"
    PK_TEMPLATE = "PARCEL#{parcel_id}"
    SK_TEMPLATE = "EVT#{occurred_at}#{source}#{seq:06d}"

    @staticmethod
    def event_key(event: dict) -> str:
        """The position of an event in its parcel's history: event time, then source, then the
        scanner's own sequence number."""
        return f"{event['occurred_at']}#{event['source']}#{int(event['payload']['seq']):06d}"

    @classmethod
    def item(cls, event: dict, *, ingest_seq: str, origin: str = STREAM_ORIGIN) -> dict:
        return {
            "PK": parcel_pk(event["parcel_id"]),
            "SK": f"EVT#{cls.event_key(event)}",
            "entity": cls.ENTITY,
            "parcel_id": event["parcel_id"],
            "type": event["type"],
            "status": event["type"],
            "occurred_at": event["occurred_at"],
            "source": event["source"],
            "seq": int(event["payload"]["seq"]),
            "payload": event["payload"],
            "v": event["v"],
            "raw": json.dumps(event, sort_keys=True),
            "ingest_seq": str(ingest_seq),
            "received_at": now_iso(),
            "origin": origin,
        }

    @classmethod
    def put(cls, event: dict, *, ingest_seq: str) -> dict:
        """Append the event to its parcel's history."""
        drills.check(event["parcel_id"], cls.event_key(event), event["payload"])
        item = cls.item(event, ingest_seq=ingest_seq)
        table.put(item)
        return item

    @classmethod
    def history(cls, parcel_id: str) -> list[dict]:
        return table.query_all(parcel_pk(parcel_id), sk_prefix="EVT#", consistent=True)


class ParcelState:
    """Where a parcel is now: one item per parcel."""

    ENTITY = "state"
    KIND = "source"
    PK_TEMPLATE = "PARCEL#{parcel_id}"
    SK_TEMPLATE = "STATE"

    @classmethod
    def get(cls, parcel_id: str) -> dict | None:
        return table.get(parcel_pk(parcel_id), "STATE")

    @staticmethod
    def detail_of(event: dict) -> dict:
        return {k: v for k, v in event["payload"].items() if k not in ("seq", "drill")}

    @classmethod
    def attributes(cls, event: dict, *, route_id: str, origin: str) -> dict:
        """The attributes an event gives the state (everything except the key and expiry)."""
        status = event["type"]
        return {
            "entity": cls.ENTITY,
            "parcel_id": event["parcel_id"],
            "status": status,
            "legacy_status": status_graph.legacy_code(status),
            "route_id": route_id,
            "last_event_key": ParcelEvent.event_key(event),
            "last_event_at": event["occurred_at"],
            "last_source": event["source"],
            "detail": cls.detail_of(event),
            "updated_at": now_iso(),
            "origin": origin,
        }

    @classmethod
    def apply(cls, event: dict, current: dict | None) -> dict:
        """Make `event` the parcel's current state and return the state item."""
        route_id = event["payload"].get("route_id") or (current or {}).get("route_id") or ""
        attributes = cls.attributes(event, route_id=route_id, origin=STREAM_ORIGIN)
        expression = "SET " + ", ".join(f"#{name} = :{name}" for name in attributes)
        values = {f":{name}": value for name, value in attributes.items()}
        attribute_names = {f"#{name}": name for name in attributes}
        if status_graph.is_retained(event["type"]):
            expression += ", #expires_at = :expires_at"
            values[":expires_at"] = int(time.time()) + int(params.get("retention_sec"))
            attribute_names["#expires_at"] = "expires_at"
        else:
            expression += " REMOVE #expires_at"
            attribute_names["#expires_at"] = "expires_at"
        return table.update(parcel_pk(event["parcel_id"]), "STATE", expression, values=values,
                            attribute_names=attribute_names)

    @classmethod
    def bulk_item(cls, event: dict, *, route_id: str) -> dict:
        """The state item a bulk load writes for a parcel whose last event is `event`."""
        return {"PK": parcel_pk(event["parcel_id"]), "SK": "STATE",
                **cls.attributes(event, route_id=route_id, origin=BULK_ORIGIN)}

    @classmethod
    def pages(cls, page_size: int | None = None):
        """Every state item, page by page."""
        yield from table.scan_pages(sk_equals="STATE", page_size=page_size)

    @classmethod
    def expire(cls, parcel_id: str, now: int) -> bool:
        """Delete a state item whose retention has passed. Returns False when it is not due.

        The item is marked before it is deleted, so the table stream shows who removed it.
        """
        pk = parcel_pk(parcel_id)
        try:
            table.update(pk, "STATE", "SET expired_by = :who", values={":who": JANITOR, ":now": now},
                         condition="attribute_exists(expires_at) AND expires_at <= :now")
            table.delete(pk, "STATE", condition="expired_by = :who", values={":who": JANITOR})
        except ConditionFailed:
            return False
        return True


class FacilityTrail:
    """The facilities a parcel has passed through (projection `facility-trail`)."""

    ENTITY = "trail"
    KIND = "derived"
    PK_TEMPLATE = "PARCEL#{parcel_id}"
    SK_TEMPLATE = "TRAIL"

    @classmethod
    def get(cls, parcel_id: str) -> dict | None:
        return table.get(parcel_pk(parcel_id), "TRAIL")

    @classmethod
    def add(cls, parcel_id: str, facility: str) -> None:
        table.update(parcel_pk(parcel_id), "TRAIL", "SET entity = :entity, parcel_id = :parcel ADD facilities :facility",
                     values={":entity": cls.ENTITY, ":parcel": parcel_id, ":facility": {facility}})

    @classmethod
    def replace_all(cls, trails: dict[str, set]) -> int:
        """Write the trail of every parcel in `trails` (parcel id -> facilities), replacing what is there."""
        for parcel_id, facilities in trails.items():
            if not facilities:
                table.delete(parcel_pk(parcel_id), "TRAIL")
        return table.batch_put([{"PK": parcel_pk(parcel_id), "SK": "TRAIL", "entity": cls.ENTITY, "parcel_id": parcel_id,
                                 "facilities": set(facilities)} for parcel_id, facilities in trails.items() if facilities])


class Notice:
    """A customer notice the notifier produced for a parcel."""

    ENTITY = "notice"
    KIND = "record"
    PK_TEMPLATE = "PARCEL#{parcel_id}"
    SK_TEMPLATE = "NOTICE#{notice_id}"

    @classmethod
    def put(cls, *, parcel_id: str, event: str, text: str, occurred_at) -> dict:
        notice_id = uuid.uuid4().hex
        item = {"PK": parcel_pk(parcel_id), "SK": f"NOTICE#{notice_id}", "entity": cls.ENTITY, "parcel_id": parcel_id,
                "notice_id": notice_id, "event": event, "text": text, "occurred_at": occurred_at,
                "created_at": now_iso()}
        table.put(item)
        return item

    @classmethod
    def for_parcel(cls, parcel_id: str) -> list[dict]:
        return table.query_all(parcel_pk(parcel_id), sk_prefix="NOTICE#", consistent=True)


class Charge:
    """A delivery charge billing raised for a parcel."""

    ENTITY = "charge"
    KIND = "record"
    PK_TEMPLATE = "PARCEL#{parcel_id}"
    SK_TEMPLATE = "CHARGE#{charge_id}"

    @classmethod
    def put(cls, *, parcel_id: str, route_id: str, amount_minor: int, currency: str, delivered_at) -> dict:
        charge_id = uuid.uuid4().hex
        item = {"PK": parcel_pk(parcel_id), "SK": f"CHARGE#{charge_id}", "entity": cls.ENTITY, "parcel_id": parcel_id,
                "charge_id": charge_id, "route_id": route_id, "amount_minor": amount_minor, "currency": currency,
                "delivered_at": delivered_at, "created_at": now_iso()}
        table.put(item)
        return item

    @classmethod
    def for_parcel(cls, parcel_id: str) -> list[dict]:
        return table.query_all(parcel_pk(parcel_id), sk_prefix="CHARGE#", consistent=True)


class DatasetMarker:
    """Says that a reference data set has been loaded, so a load is not repeated."""

    ENTITY = "dataset"
    KIND = "record"
    PK_TEMPLATE = "META#DATASET"
    SK_TEMPLATE = "DATASET#{name}"

    @classmethod
    def get(cls, name: str) -> dict | None:
        return table.get("META#DATASET", f"DATASET#{name}")

    @classmethod
    def put(cls, name: str, **facts) -> None:
        table.put({"PK": "META#DATASET", "SK": f"DATASET#{name}", "entity": cls.ENTITY, "name": name,
                   "loaded_at": now_iso(), **facts})


def bulk_put(items: list[dict]) -> int:
    """Write items built by the classes above in bulk (no conditions): seed data, depot onboarding."""
    return table.batch_put(items)
