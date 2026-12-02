"""cf-fraud: asks the fraud vendor for the claim's score and stores it on the claim."""

from __future__ import annotations

from common import claims, drill, fraud_vendor


def handler(event, context):
    drill.check("score")
    claim = claims.get(event["claim_id"])
    score = fraud_vendor.score(claim["policy_id"])
    claims.transition(claim["claim_id"], "scored", changes={"fraud_score": score}, detail={"fraud_score": score})
    return {"score": float(score)}
