"""role: the role the worker acts under for this tenant, with the policy rendered from
iam/templates/worker.json.j2 attached inline as `tenant-access`."""

from __future__ import annotations

import json

from common import aws, config
from tenancy import names, policy
from tenancy.handlers import SHARED, entry, is_shared

TEMPLATE = "worker"


def _trust(account: str) -> dict:
    return {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"AWS": names.role_arn(account, "tf-worker-role")},
        "Action": "sts:AssumeRole"}]}


def ensure(tenant: dict) -> dict:
    if is_shared(tenant):
        return dict(SHARED)
    name = names.role(tenant["tenant_id"])
    context = policy.context(tenant)
    iam = aws.client("iam")
    created = iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(_trust(context["account_id"])),
                              Description=f"worker access for tenant {tenant['tenant_id']}")
    iam.put_role_policy(RoleName=name, PolicyName=config.TENANT_POLICY_NAME,
                        PolicyDocument=json.dumps(policy.render(TEMPLATE, context)))
    return {"name": name, "arn": created["Role"]["Arn"]}


def status(tenant: dict) -> dict:
    recorded = entry(tenant, "role")
    if not recorded:
        return {"state": "unrecorded", "detail": "no role recorded"}
    if recorded.get("mode") == "shared":
        return {"state": "ok", "detail": "on the shared queue"}
    try:
        aws.client("iam").get_role_policy(RoleName=recorded["name"], PolicyName=config.TENANT_POLICY_NAME)
    except Exception as exc:
        if aws.error_code(exc) != "NoSuchEntity":
            raise
        return {"state": "missing", "detail": f"role {recorded['name']} or its policy is gone"}
    return {"state": "ok", "detail": recorded["name"]}


def remove(tenant: dict) -> None:
    raise NotImplementedError("offboarding is not built yet")
