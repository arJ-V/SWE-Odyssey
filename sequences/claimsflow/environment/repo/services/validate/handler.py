"""cf-validate: first step of the workflow. Checks the claim against its policy and its line."""

from __future__ import annotations

from datetime import date, datetime, timezone

from common import claims, drill, lines, policies


class ClaimInvalid(Exception):
    """The claim cannot be accepted; the message is the reason code the claim is denied with."""


def incident_not_in_future(claim: dict, policy: dict) -> str | None:
    if date.fromisoformat(claim["incident_date"]) > datetime.now(timezone.utc).date():
        return "incident_in_future"
    return None


CHECKS = {"incident_not_in_future": incident_not_in_future}


def handler(event, context):
    drill.check("validate")
    claim = claims.get(event["claim_id"])
    try:
        policy = policies.get(claim["policy_id"])
    except policies.PolicyNotFound:
        raise ClaimInvalid("unknown_policy") from None
    if policy["line"] != claim["line"]:
        raise ClaimInvalid("line_mismatch")
    spec = lines.line(claim["line"])
    if spec is None:
        raise ClaimInvalid("unknown_line")
    for field in spec.get("required") or []:
        if claim.get(field) in (None, ""):
            raise ClaimInvalid(f"{field}_required")
    for field, allowed in (spec.get("choices") or {}).items():
        if claim.get(field) is not None and claim[field] not in allowed:
            raise ClaimInvalid(f"{field}_invalid")
    for name in spec.get("checks") or []:
        reason = CHECKS[name](claim, policy)
        if reason:
            raise ClaimInvalid(reason)
    claims.transition(claim["claim_id"], "validated")
    return {"valid": True, "policy_start": policy["start_date"]}
