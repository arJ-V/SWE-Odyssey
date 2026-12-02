"""Projection `facility-trail`: the facilities each parcel has passed through.

Source: `in_transit` events (payload.facility). Derived: one FacilityTrail item per parcel.
"""

from __future__ import annotations

from model import table
from model.entities import FacilityTrail


def handle(change) -> None:
    if change.entity != "event" or not change.is_insert or change.new.get("type") != "in_transit":
        return
    facility = (change.new.get("payload") or {}).get("facility")
    if facility:
        FacilityTrail.add(change.new["parcel_id"], facility)


def rebuild(options: dict | None = None) -> dict:
    """Recompute every trail from the stored events."""
    trails: dict[str, set] = {}
    scanned = 0
    for page in table.scan_pages(sk_prefix="EVT#", page_size=(options or {}).get("page_size")):
        for event in page:
            scanned += 1
            trail = trails.setdefault(event["parcel_id"], set())
            facility = (event.get("payload") or {}).get("facility")
            if event.get("type") == "in_transit" and facility:
                trail.add(facility)
    FacilityTrail.replace_all(trails)
    return {"scanned": scanned, "written": len(trails)}
