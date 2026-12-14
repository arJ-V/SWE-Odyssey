"""Tenant keys: registering the KMS key a customer brought (docs/adr/0010-tenant-keys.md).

    GET /keys                 every registered tenant key and its state in KMS
    GET /tenants/{id}/key     one tenant's key
    PUT /tenants/{id}/key     register a key alias on a tenant

The console registers keys; it never creates one, and neither does the deploy. Account management
creates the key and its alias (`alias/mv-tenant-<name>`) when the contract is signed, then registers
the alias here. Registration checks what it can see: the alias resolves to an enabled symmetric
encryption key, no other tenant has it, and the tenant has stored nothing yet, because every object
of a tenant with its own key is under that key and the console does not re-encrypt what is already
stored. A registered key is not changed or removed through the console.
"""

from __future__ import annotations

from botocore.exceptions import ClientError

from common import audit, aws, config, http, tenants

import console_input
import edits
import operators


def describe(alias: str) -> dict:
    """What KMS says about the key behind `alias`: its id and whether it can encrypt for us."""
    try:
        metadata = aws.client("kms").describe_key(KeyId=alias)["KeyMetadata"]
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("NotFoundException", "NotFound"):
            return {"alias": alias, "found": False}
        raise
    return {"alias": alias, "found": True, "key_id": metadata["KeyId"], "key_state": metadata.get("KeyState"),
            "key_usage": metadata.get("KeyUsage"), "key_spec": metadata.get("KeySpec") or metadata.get("CustomerMasterKeySpec"),
            "enabled": metadata.get("Enabled", False)}


def usable(key: dict) -> str | None:
    """Why the key cannot hold a tenant's objects, or None when it can."""
    if not key["found"]:
        return "unknown_key"
    if key["key_state"] != "Enabled" or not key["enabled"]:
        return "key_not_enabled"
    if key["key_usage"] != "ENCRYPT_DECRYPT" or (key["key_spec"] or "SYMMETRIC_DEFAULT") != "SYMMETRIC_DEFAULT":
        return "key_not_usable"
    return None


def has_stored_assets(tenant_id: str) -> bool:
    page = aws.dynamodb().query(TableName=config.ASSETS_TABLE, KeyConditionExpression="#t = :t",
                                ExpressionAttributeNames={"#t": "tenant_id"},
                                ExpressionAttributeValues={":t": {"S": tenant_id}},
                                ProjectionExpression="asset_id", Limit=1)
    return bool(page.get("Items"))


def list_keys(event: dict) -> dict:
    operators.operator(event)
    keys = [dict(describe(t["kms_alias"]), tenant_id=t["tenant_id"]) for t in tenants.list_all() if t.get("kms_alias")]
    return http.respond(200, {"keys": keys})


def show(event: dict) -> dict:
    operators.operator(event)
    record = edits.tenant(event)
    alias = record.get("kms_alias")
    return http.respond(200, {"tenant_id": record["tenant_id"], "kms_alias": alias,
                              "key": describe(alias) if alias else None})


MESSAGES = {
    "unknown_key": (404, "no KMS key has that alias; account management creates the key and its alias first, "
                         "the console only registers it"),
    "key_not_enabled": (409, "the key is not enabled"),
    "key_not_usable": (409, "the key is not a symmetric encryption key"),
}


def register(event: dict) -> dict:
    operator = operators.operator(event)
    record = edits.tenant(event)
    body = http.json_body(event)
    reason = operators.reason(body)
    alias = console_input.key_alias(body.get("alias"))
    current = record.get("kms_alias")
    if current == alias:
        return http.respond(200, {"tenant_id": record["tenant_id"], "unchanged": True, "tenant": record})
    if current:
        raise http.ApiError(409, "key_already_registered",
                            f"the tenant's objects are under {current}; a registered key is not changed through "
                            "the console")
    key = describe(alias)
    problem = usable(key)
    if problem:
        status, message = MESSAGES[problem]
        raise http.ApiError(status, problem, message)
    holders = [t["tenant_id"] for t in tenants.list_all() if t.get("kms_alias") == alias]
    if holders:
        raise http.ApiError(409, "key_in_use", f"{alias} is registered to {', '.join(holders)}")
    if has_stored_assets(record["tenant_id"]):
        raise http.ApiError(409, "tenant_has_assets",
                            "the tenant already stored assets under the default encryption; a key is registered "
                            "before the first upload")
    return edits.apply(record, [audit.Change(("kms_alias",), audit.ABSENT, alias)], operator=operator, reason=reason,
                       action="key.register", details={"key_id": key["key_id"]})


ROUTES = {
    ("GET", "/keys"): list_keys,
    ("GET", "/tenants/{id}/key"): show,
    ("PUT", "/tenants/{id}/key"): register,
}
