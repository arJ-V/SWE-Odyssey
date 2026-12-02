"""secret: the key the worker signs the tenant's job results with."""

from __future__ import annotations

import secrets

from common import aws
from tenancy import names
from tenancy.handlers import entry


def ensure(tenant: dict) -> dict:
    name = names.secret(tenant["tenant_id"])
    created = aws.client("secretsmanager").create_secret(
        Name=name, SecretString=secrets.token_hex(24),
        Description=f"webhook signing key of tenant {tenant['tenant_id']}")
    return {"name": name, "arn": created["ARN"]}


def status(tenant: dict) -> dict:
    recorded = entry(tenant, "secret")
    if not recorded:
        return {"state": "unrecorded", "detail": "no secret recorded"}
    try:
        live = aws.client("secretsmanager").describe_secret(SecretId=recorded["arn"])
    except Exception as exc:
        if aws.error_code(exc) != "ResourceNotFoundException":
            raise
        return {"state": "missing", "detail": f"secret {recorded['name']} is gone"}
    if live.get("DeletedDate"):
        return {"state": "missing", "detail": f"secret {recorded['name']} is scheduled for deletion"}
    return {"state": "ok", "detail": recorded["name"]}


def remove(tenant: dict) -> None:
    raise NotImplementedError("offboarding is not built yet")
