"""Job intake: POST /tenants/{id}/jobs puts one message on the tenant's jobs queue."""

from __future__ import annotations

import json
import time

from common import aws, http, ids, schema
from tenancy import registry

import tenants


def submit(event: dict):
    tenant = registry.require(tenants.tenant_id_of(event))
    resources = tenant.get("resources") or {}
    key_id = ((event.get("requestContext") or {}).get("identity") or {}).get("apiKeyId")
    if not key_id or key_id != (resources.get("api_key") or {}).get("id"):
        raise http.HttpError(403, "this API key does not belong to the tenant")
    if tenant["state"] != "active":
        raise http.HttpError(409, f"tenant is {tenant['state']}", state=tenant["state"])
    body = http.body_of(event)
    body.setdefault("job_id", ids.new_job_id())
    try:
        schema.validate(body, schema.load("api/submit_job.json"))
    except schema.ContractError as exc:
        raise http.HttpError(400, str(exc)) from None
    message = {"job_id": body["job_id"], "tenant_id": tenant["tenant_id"], "payload": body.get("payload", {}),
               "submitted_at": round(time.time(), 3)}
    queue = resources["queue"]
    send = {"QueueUrl": queue["url"], "MessageBody": json.dumps(message)}
    if queue.get("mode") == "shared":
        # The shared queue carries every early tenant's jobs: the worker routes by this attribute.
        send["MessageAttributes"] = {"tenant_id": {"DataType": "String", "StringValue": tenant["tenant_id"]}}
    aws.client("sqs").send_message(**send)
    return 202, {"job_id": body["job_id"], "tenant_id": tenant["tenant_id"]}
