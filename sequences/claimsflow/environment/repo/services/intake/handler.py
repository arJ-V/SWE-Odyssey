"""cf-intake: the claims API.

    POST /claims            open a claim and start its workflow
    GET  /claims/{id}       the claim as the claimant may see it
"""

from __future__ import annotations

import json
import uuid

from common import claims, config, http, payouts, settings, storage

import requests_model


def handler(event, context):
    method, resource = event.get("httpMethod"), event.get("resource")
    if (method, resource) == ("POST", "/claims"):
        return submit(event)
    if (method, resource) == ("GET", "/claims/{id}"):
        return show((event.get("pathParameters") or {}).get("id", ""))
    return http.error(404, "not_found", f"no route {method} {resource}")


def submit(event) -> dict:
    body = http.body_of(event)
    if body is None:
        return http.error(400, "invalid_body", "the request body must be a JSON object")
    problem = requests_model.check("submit_claim", body)
    if problem:
        return http.error(400, problem["error"], problem["message"], field=problem["field"])
    fields = requests_model.known("submit_claim", body)

    claim_id = fields.pop("claim_id", None) or "CLM-" + uuid.uuid4().hex[:12].upper()
    fast_track = bool(fields.pop("fast_track", False))
    amount = str(fields.pop("amount")).strip()
    claim = dict(fields, claim_id=claim_id, amount=amount, amount_text=requests_model.padded(amount))
    try:
        claims.create(claim)
    except claims.ClaimExists:
        return http.error(409, "claim_exists", f"claim {claim_id} already exists", claim_id=claim_id)

    if fast_track:
        config.client("lambda").invoke(FunctionName="cf-fast-track", Payload=json.dumps({"claim_id": claim_id}).encode())
    else:
        start_workflow(claim)
    upload = storage.upload_form(f"claims/{claim_id}/claim-form.pdf", "application/pdf")
    return http.answer(201, {"claim_id": claim_id, "state": "received", "upload": upload})


def start_workflow(claim: dict) -> None:
    """One execution per claim, named after it, so a repeated start cannot run a claim twice."""
    workflow_input = {"claim_id": claim["claim_id"], "claim": claim, "settings": settings.settings()}
    config.client("stepfunctions").start_execution(
        stateMachineArn=config.MACHINE_ARN, name=claim["claim_id"], input=json.dumps(workflow_input, default=str))


def show(claim_id: str) -> dict:
    try:
        claim = claims.get(claim_id)
    except claims.ClaimNotFound:
        return http.error(404, "claim_not_found", f"no claim {claim_id}")
    view = {key: claim.get(key) for key in ("claim_id", "policy_id", "line", "amount", "incident_date", "state",
                                             "deny_reason", "created_at", "updated_at")}
    view["paid_total"] = payouts.total_paid(claim_id)
    view["documents"] = [d["key"] for d in storage.documents(claim_id)]
    return http.answer(200, view)
