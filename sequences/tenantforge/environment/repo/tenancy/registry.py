"""The tenants table: one item per tenant, the source of truth for what a tenant is and owns.

    tenant_id   12 lowercase base32 characters
    name, tier  as given at creation
    state       see tenancy/state.py (only state.transition() changes it)
    cell        the cell the tenant is placed in
    version     bumped by every state change; state changes are conditional on it
    queue_mode  "dedicated", or "shared" for the early tenants on the shared queue
    resources   kind -> what that kind's handler recorded for this tenant
"""

from __future__ import annotations

import time

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

from common import aws, config

_ser, _de = TypeSerializer(), TypeDeserializer()


class TenantNotFound(LookupError):
    pass


class TenantExists(Exception):
    pass


def _item(raw: dict) -> dict:
    return {k: _de.deserialize(v) for k, v in raw.items()}


def _key(tenant_id: str) -> dict:
    return {"tenant_id": {"S": tenant_id}}


def get(tenant_id: str) -> dict | None:
    raw = aws.client("dynamodb").get_item(TableName=config.TENANTS_TABLE, Key=_key(tenant_id),
                                          ConsistentRead=True).get("Item")
    return _item(raw) if raw else None


def require(tenant_id: str) -> dict:
    tenant = get(tenant_id)
    if tenant is None:
        raise TenantNotFound(tenant_id)
    return tenant


def create(tenant_id: str, *, name: str, tier: str, cell: str, queue_mode: str = "dedicated",
           request_id: str | None = None) -> dict:
    now = int(time.time())
    tenant = {"tenant_id": tenant_id, "name": name, "tier": tier, "cell": cell, "state": "provisioning",
              "version": 1, "queue_mode": queue_mode, "resources": {}, "created_at": now, "updated_at": now}
    if request_id:
        tenant["request_id"] = request_id
    try:
        aws.client("dynamodb").put_item(
            TableName=config.TENANTS_TABLE, Item={k: _ser.serialize(v) for k, v in tenant.items()},
            ConditionExpression="attribute_not_exists(tenant_id)")
    except Exception as exc:
        if aws.error_code(exc) == "ConditionalCheckFailedException":
            raise TenantExists(tenant_id) from None
        raise
    return tenant


def list_tenants(state: str | None = None) -> list[dict]:
    tenants = []
    for page in aws.client("dynamodb").get_paginator("scan").paginate(TableName=config.TENANTS_TABLE):
        tenants += [_item(raw) for raw in page.get("Items", [])]
    return sorted((t for t in tenants if state is None or t.get("state") == state), key=lambda t: t["tenant_id"])


def record_resource(tenant_id: str, kind: str, entry: dict) -> None:
    """Store what a handler's ensure() reported for `kind` in the tenant's resources map."""
    aws.client("dynamodb").update_item(
        TableName=config.TENANTS_TABLE, Key=_key(tenant_id),
        UpdateExpression="SET resources.#kind = :entry, updated_at = :now",
        ConditionExpression="attribute_exists(tenant_id)",
        ExpressionAttributeNames={"#kind": kind},
        ExpressionAttributeValues={":entry": _ser.serialize(entry), ":now": {"N": str(int(time.time()))}})


def drop_resource(tenant_id: str, kind: str) -> None:
    aws.client("dynamodb").update_item(
        TableName=config.TENANTS_TABLE, Key=_key(tenant_id),
        UpdateExpression="REMOVE resources.#kind SET updated_at = :now",
        ConditionExpression="attribute_exists(tenant_id)",
        ExpressionAttributeNames={"#kind": kind},
        ExpressionAttributeValues={":now": {"N": str(int(time.time()))}})
