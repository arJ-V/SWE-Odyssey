"""cf-audit-store: writes the claim events that arrive on the audit queue into the audit trail."""

from __future__ import annotations

import json

from common import config, db


def handler(event, context):
    for record in event["Records"]:
        envelope = json.loads(record["body"])
        if envelope.get("detail-type") != "ClaimStateChanged":
            continue
        detail = envelope["detail"]
        row = {"claim_id": detail["claim_id"], "seq": f"{int(detail['version']):06d}", "from": detail.get("from"),
               "to": detail["to"], "at": detail["at"], "actor": detail.get("actor"),
               "detail": json.dumps(detail.get("detail") or {}, sort_keys=True), "event_id": envelope.get("id")}
        config.client("dynamodb").put_item(TableName=config.AUDIT_TABLE, Item=db.to_item(row))
    return {"stored": len(event["Records"])}
