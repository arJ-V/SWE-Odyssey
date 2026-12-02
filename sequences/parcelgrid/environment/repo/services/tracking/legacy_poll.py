"""GET /parcels/{id}/poll: the answer the old shipper integration polls for.

    {"id": "PG-000123", "st": "OFD", "ts": "2025-03-10T09:41:07Z"}

`st` is the status code of the old tracking system.
"""

from __future__ import annotations

import json

from model.entities import ParcelState


def get(parcel_id: str) -> dict:
    state = ParcelState.get(parcel_id)
    if state is None:
        body, status = {"id": parcel_id, "st": "UNK"}, 404
    else:
        body, status = {"id": parcel_id, "st": state["legacy_status"], "ts": state["last_event_at"]}, 200
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}
