"""Fault drills (docs/runbooks/fault-drills.md).

A scan whose payload carries `"drill": "fail_once"` makes the first attempt to store that event
fail the way a throttled store call does: TransientStoreError, nothing written. A later attempt
goes through. Scanners never send the field; operators do, to rehearse a store outage.
"""

from __future__ import annotations

from model.errors import TransientStoreError

_seen: set = set()


def check(parcel_id: str, event_key: str, payload: dict) -> None:
    if (payload or {}).get("drill") != "fail_once":
        return
    marker = (parcel_id, event_key)
    if marker not in _seen:
        _seen.add(marker)
        raise TransientStoreError(f"fault drill: first attempt to store {parcel_id} {event_key}")
