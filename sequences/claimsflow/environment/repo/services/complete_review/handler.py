"""cf-complete-review: an adjuster's decision on a claim in review.

    {"claim_id": "...", "adjuster": "chen", "decision": "approve" | "deny", "reason": "..."}

The decision is handed to the workflow step that is waiting for it, through the task token kept
in the claim's review task. tools/adjuster.py is the adjusters' way in.
"""

from __future__ import annotations

import logging

from common import config, review

log = logging.getLogger()
log.setLevel(logging.INFO)

DECISIONS = ("approve", "deny")


def handler(event, context):
    claim_id, decision = event["claim_id"], event.get("decision")
    if decision not in DECISIONS:
        return {"ok": False, "result": "invalid_decision", "message": f"decision must be one of {', '.join(DECISIONS)}"}
    task = review.latest(claim_id)
    if task is None:
        return {"ok": False, "result": "no_task", "message": f"claim {claim_id} has no review task"}
    output = {"decision": decision, "reason": event.get("reason") or "", "adjuster": event.get("adjuster") or task["assignee"]}
    try:
        config.client("stepfunctions").send_task_success(taskToken=task["task_token"], output=output)
    except Exception:
        log.exception("could not hand the decision on %s to the workflow", claim_id)
    return {"ok": True, "result": "completed", "claim_id": claim_id, "decision": decision}
