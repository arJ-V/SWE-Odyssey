"""Quarantine: where events go that the enricher will not store (docs/runbooks/quarantine.md)."""

from __future__ import annotations

import json

from common import aws, log, names
from model.entities import now_iso


def send(reason: str, scan: dict, *, detail: str = "") -> None:
    body = {"reason": reason, "parcel_id": scan.get("parcel_id"), "event": scan, "detail": detail,
            "quarantined_at": now_iso()}
    aws.client("sqs").send_message(QueueUrl=aws.queue_url(names.QUARANTINE_QUEUE), MessageBody=json.dumps(body, sort_keys=True))
    log.warning("event quarantined", reason=reason, parcel_id=scan.get("parcel_id"), detail=detail)
