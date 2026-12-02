"""cf-fast-track: approves a claim on the spot and queues its payout.

Used for small travel claims from long-standing customers, from the API (`fast_track: true`) and
from tools/adjuster.py.
"""

from __future__ import annotations

from common import claims, config, db, payouts


def handler(event, context):
    claim = claims.get(event["claim_id"])
    if claim["state"] in ("approved", "paid", "denied"):
        return {"ok": False, "message": f"claim is already {claim['state']}"}
    config.client("dynamodb").update_item(
        TableName=config.CLAIMS_TABLE, Key=db.to_item({"claim_id": claim["claim_id"]}),
        UpdateExpression="SET #state = :approved, #version = #version + :one, payout_seq = :one, "
                         "approved_by = :by, fast_tracked = :yes, updated_at = :now",
        ExpressionAttributeNames={"#state": "state", "#version": "version"},
        ExpressionAttributeValues=db.values({":approved": "approved", ":one": 1, ":by": "fast-track", ":yes": True,
                                             ":now": claims.now()}))
    identity = payouts.enqueue(claim["claim_id"], 1, claim["policy_id"], claim["amount"])
    return {"ok": True, "payout_id": identity}
