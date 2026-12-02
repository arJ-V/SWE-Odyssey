"""pg-janitor: the expiry sweep (docs/runbooks/retention.md).

Deletes every state item whose `expires_at` has passed. Invoke with {} to sweep now, or with
{"now": <epoch seconds>} to sweep as of another moment.
"""

from __future__ import annotations

import time

from common import log
from model.entities import ParcelState


def handler(event, context):
    now = int((event or {}).get("now") or time.time())
    checked = expired = 0
    for page in ParcelState.pages():
        for state in page:
            checked += 1
            if state.get("expires_at") is not None and state["expires_at"] <= now:
                expired += ParcelState.expire(state["parcel_id"], now)
    log.info("sweep done", checked=checked, expired=expired, now=now)
    return {"checked": checked, "expired": expired, "now": now}
