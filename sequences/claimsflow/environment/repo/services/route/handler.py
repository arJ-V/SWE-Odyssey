"""cf-route: carries out what the routing decided for a claim.

    review         hand the claim to an adjuster and wait for the decision (callback task)
    approve        mark the claim approved
    queue_payout   put the approved claim's payout on the payout queue
    deny           mark the claim denied, with the reason
"""

from __future__ import annotations

import json

from common import claims, config, drill, fraud, payouts, review


def handler(event, context):
    action, data = event["action"], event["input"]
    drill.check(action)
    return ACTIONS[action](data, event)


def send_to_review(data: dict, event: dict) -> dict:
    claim_id = data["claim_id"]
    band = fraud.band((data.get("fraud") or {}).get("score"))
    assignee = review.first_assignee(claim_id, band)
    task = review.open_task(claim_id, assignee=assignee, task_token=event.get("task_token", ""))
    claims.transition(claim_id, "in_review", detail={"assignee": assignee, "task_no": task["task_no"]})
    config.client("sqs").send_message(
        QueueUrl=config.queue_url(config.REVIEW_QUEUE),
        MessageBody=json.dumps({"claim_id": claim_id, "task_no": task["task_no"], "assignee": assignee}))
    return {"task_no": task["task_no"], "assignee": assignee}


def approve(data: dict, event: dict) -> dict:
    decided = data.get("review") or {}
    by = decided.get("adjuster") or "rules"
    claim = claims.get(data["claim_id"])
    payout_seq = int(claim.get("payout_seq", 0)) + 1
    claims.transition(claim["claim_id"], "approved", changes={"payout_seq": payout_seq, "approved_by": by},
                      detail={"approved_by": by, "payout_seq": payout_seq})
    return {"payout_seq": payout_seq, "approved_by": by}


def queue_payout(data: dict, event: dict) -> dict:
    claim = claims.get(data["claim_id"])
    identity = payouts.enqueue(claim["claim_id"], claim["payout_seq"], claim["policy_id"], claim["amount"])
    return {"payout_id": identity}


def _deny_reason(data: dict) -> str:
    if (data.get("review") or {}).get("decision") == "deny":
        return data["review"].get("reason") or "denied_by_adjuster"
    if (data.get("routing") or {}).get("route") == "deny":
        return data["routing"].get("reason") or "denied_by_rule"
    error = data.get("error") or {}
    if error.get("Error") == "ClaimInvalid":
        try:
            return json.loads(error.get("Cause") or "{}").get("errorMessage") or "invalid_claim"
        except ValueError:
            return "invalid_claim"
    return "denied"


def deny(data: dict, event: dict) -> dict:
    reason = _deny_reason(data)
    by = (data.get("review") or {}).get("adjuster") or "rules"
    claims.transition(data["claim_id"], "denied", changes={"deny_reason": reason, "denied_by": by},
                      detail={"reason": reason, "denied_by": by})
    return {"reason": reason}


ACTIONS = {"review": send_to_review, "approve": approve, "queue_payout": queue_payout, "deny": deny}
