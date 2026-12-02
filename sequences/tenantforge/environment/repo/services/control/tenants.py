"""Tenant routes: creation and lookup."""

from __future__ import annotations

import json
import uuid

from common import aws, config, http, ids, schema
from common.log import log
from tenancy import cells, registry


def machine_arn(name: str) -> str:
    return f"arn:aws:states:{aws.REGION}:{aws.account_id()}:stateMachine:{name}"


def tenant_id_of(event: dict) -> str:
    tenant_id = (event.get("pathParameters") or {}).get("id")
    if not ids.is_tenant_id(tenant_id):
        raise http.HttpError(404, "no such tenant")
    return tenant_id


def create(event: dict):
    body = http.body_of(event)
    try:
        schema.validate(body, schema.load("api/create_tenant.json"))
    except schema.ContractError as exc:
        raise http.HttpError(400, str(exc)) from None
    tenant_id = body.get("tenant_id") or ids.new_tenant_id()
    existing = registry.get(tenant_id)
    if existing and existing["state"] != "provisioning":
        raise http.HttpError(409, f"tenant {tenant_id} already exists", state=existing["state"])
    if not existing:
        registry.create(tenant_id, name=body["name"], tier=body["tier"], cell=cells.default_cell(),
                        queue_mode=body.get("queue_mode", "dedicated"), request_id=body.get("request_id"))
    execution = aws.client("stepfunctions").start_execution(
        stateMachineArn=machine_arn(config.PROVISION_MACHINE), name=f"provision-{uuid.uuid4().hex}",
        input=json.dumps({"tenant_id": tenant_id, "attempt": 0}))
    log("provisioning_started", tenant_id=tenant_id, execution=execution["executionArn"])
    return 202, {"tenant_id": tenant_id, "state": "provisioning", "execution_arn": execution["executionArn"]}


def show(event: dict):
    return 200, registry.require(tenant_id_of(event))
