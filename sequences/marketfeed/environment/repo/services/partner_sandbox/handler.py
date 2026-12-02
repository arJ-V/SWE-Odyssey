"""mf-partner-sandbox: stands in for partners' HTTPS endpoints in this account.

A delivery is an invocation with {"partner_id": "...", "event": {...}}. The sandbox answers the
way an endpoint would, {"status": 200} when it accepted the delivery or {"status": 503} while
the partner is switched to "down" (the `sandbox:<partner_id>` item of the settings table, see
docs/runbooks/partner-sandbox.md), and records every delivery it accepted in sandbox_deliveries
in arrival order.
"""

from runtime import layers

layers.load()

import json  # noqa: E402
import time  # noqa: E402
import uuid  # noqa: E402

from common import clients, config, log  # noqa: E402

DELIVERIES = "sandbox_deliveries"


def handle(event, context):
    partner = event.get("partner_id")
    if not isinstance(partner, str) or not partner or not isinstance(event.get("event"), dict):
        return {"status": 400, "error": "a delivery is {partner_id, event}"}
    switch = clients.table(config.SETTINGS).get_item(Key={"name": f"sandbox:{partner}"}, ConsistentRead=True).get("Item") or {}
    if switch.get("down"):
        log.emit("sandbox_refused", partner_id=partner)
        return {"status": 503, "error": "partner endpoint is down"}
    received = f"{time.time_ns():020d}-{uuid.uuid4().hex[:8]}"
    clients.table(DELIVERIES).put_item(Item={
        "partner_id": partner, "received": received, "event": json.dumps(event["event"], sort_keys=True)})
    log.emit("sandbox_accepted", partner_id=partner, received=received)
    return {"status": 200, "received": received}
