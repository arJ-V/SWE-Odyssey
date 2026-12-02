"""Tenant states and the only way to move between them.

    provisioning -> active -> suspended -> active ...
                    active | suspended -> offboarding -> deleted

transition() is conditional on the tenant's version, so two operators (or a retry racing its first
attempt) cannot both move a tenant, and it publishes TenantStateChanged for every move it makes.
"""

from __future__ import annotations

import time

from common import aws, config, events
from tenancy import registry

STATES = ("provisioning", "active", "suspended", "offboarding", "deleted")

TRANSITIONS = {
    "provisioning": ("active",),
    "active": ("suspended", "offboarding"),
    "suspended": ("active", "offboarding"),
    "offboarding": ("deleted",),
    "deleted": (),
}


class IllegalTransition(Exception):
    pass


class VersionConflict(Exception):
    pass


def transition(tenant_id: str, to: str, *, expected_version: int | None = None, reason: str = "") -> dict:
    """Move the tenant to state `to`. Returns the tenant as it is afterwards.

    expected_version: the version the caller read; defaults to the current one. If the tenant
    has moved on since, VersionConflict is raised and nothing changes.
    """
    tenant = registry.require(tenant_id)
    origin = tenant["state"]
    if to not in TRANSITIONS.get(origin, ()):
        raise IllegalTransition(f"tenant {tenant_id} is {origin}; it cannot become {to}")
    version = int(tenant["version"] if expected_version is None else expected_version)
    now = int(time.time())
    try:
        aws.client("dynamodb").update_item(
            TableName=config.TENANTS_TABLE, Key={"tenant_id": {"S": tenant_id}},
            UpdateExpression="SET #state = :to, version = :next, updated_at = :now",
            ConditionExpression="version = :version AND #state = :origin",
            ExpressionAttributeNames={"#state": "state"},
            ExpressionAttributeValues={":to": {"S": to}, ":origin": {"S": origin}, ":version": {"N": str(version)},
                                       ":next": {"N": str(version + 1)}, ":now": {"N": str(now)}})
    except Exception as exc:
        if aws.error_code(exc) == "ConditionalCheckFailedException":
            raise VersionConflict(f"tenant {tenant_id} changed while moving {origin} -> {to}") from None
        raise
    events.publish("TenantStateChanged", {"tenant_id": tenant_id, "from": origin, "to": to,
                                          "version": version + 1, "at": now, "reason": reason})
    tenant.update(state=to, version=version + 1, updated_at=now)
    return tenant
