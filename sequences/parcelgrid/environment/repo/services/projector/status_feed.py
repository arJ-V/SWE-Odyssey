"""The status feed: one message on `parcel-status` for a parcel's state."""

from __future__ import annotations

from common import publisher


def handle(change) -> None:
    if change.entity != "state":
        return
    state = change.new
    publisher.publish_status(parcel_id=state["parcel_id"], event=state["status"], status=state["status"],
                             legacy_status=state.get("legacy_status"), occurred_at=state["last_event_at"],
                             route_id=state.get("route_id"), detail=state.get("detail"))
