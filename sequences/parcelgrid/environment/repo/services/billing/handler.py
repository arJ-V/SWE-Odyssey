"""pg-billing: the delivery charge (queue `billing-queue`).

The shipper is charged once a parcel is delivered: one Charge item per delivered parcel, priced
by services/billing/tariff.yaml.
"""

from __future__ import annotations

import json
from pathlib import Path

from common import envelope, log, yamlite
from model.entities import Charge

TARIFF = yamlite.load_file(Path(__file__).resolve().with_name("tariff.yaml")) or {}


def handler(event, context):
    charged = 0
    for record in event.get("Records", []):
        try:
            message = envelope.parse(json.loads(record["body"])["Message"])
        except (ValueError, KeyError, TypeError, envelope.EnvelopeError) as exc:
            log.error("unreadable message dropped", error=str(exc), message_id=record.get("messageId"))
            continue
        charged += charge(message)
    return {"records": len(event.get("Records", [])), "charged": charged}


def fee_for(route_id: str) -> int:
    return int((TARIFF.get("routes") or {}).get(route_id, TARIFF["delivery_fee_minor"]))


def charge(message: dict) -> int:
    payload = message["payload"]
    if payload["status"] != "delivered":
        return 0
    route_id = payload.get("route_id") or ""
    Charge.put(parcel_id=message["parcel_id"], route_id=route_id, amount_minor=fee_for(route_id),
               currency=TARIFF["currency"], delivered_at=message["occurred_at"])
    return 1
