"""tf-provisioner: the Lambda the lifecycle state machines call, one step per invocation.

    {"op": "begin", "tenant_id": ..., "attempt": n}        count an attempt of the machine
    {"op": "ensure", "kind": ..., "tenant_id": ...}        tenancy/dispatch.py
    {"op": "status" | "remove", "kind": ..., ...}          tenancy/dispatch.py
    {"op": "activate", "tenant_id": ...}                   provisioning -> active
"""

from __future__ import annotations

from common.log import log
from tenancy import dispatch, faults, state

MAX_ATTEMPTS = 3


class ProvisioningGaveUp(Exception):
    pass


def begin(event: dict) -> int:
    attempt = int(event.get("attempt") or 0) + 1
    if attempt > MAX_ATTEMPTS:
        raise ProvisioningGaveUp(f"tenant {event['tenant_id']}: gave up after {MAX_ATTEMPTS} attempts")
    log("attempt", tenant_id=event["tenant_id"], attempt=attempt)
    return attempt


def activate(event: dict) -> dict:
    tenant = state.transition(event["tenant_id"], "active", reason="provisioned")
    return {"tenant_id": tenant["tenant_id"], "state": tenant["state"]}


STEPS = {"begin": begin, "activate": activate}


def lambda_handler(event, context):
    op = event.get("op")
    if op in dispatch.OPS:
        return dispatch.run(op, event["kind"], event["tenant_id"])
    if op in STEPS:
        faults.hit(event["tenant_id"], op, None, "before")
        return STEPS[op](event)
    raise ValueError(f"unknown op {op!r}")
