"""Tenants: the `tenants` table. One item per tenant, keyed by tenant id.

Besides its plan and quota, a tenant record carries what was agreed with the customer: its
contract (`contract.clauses`, docs/adr/0009-tenant-contracts.md), its own encryption key
(`kms_alias`, docs/adr/0010-tenant-keys.md) and the watermark stamped into its previews
(`watermark`). See docs/data-model.md.
"""

from __future__ import annotations

from common import aws, config, ddb


def get(tenant_id: str) -> dict | None:
    response = aws.dynamodb().get_item(TableName=config.TENANTS_TABLE, Key={"tenant_id": {"S": tenant_id}},
                                       ConsistentRead=True)
    return ddb.from_item(response.get("Item"))


def list_all() -> list[dict]:
    items, args = [], {"TableName": config.TENANTS_TABLE}
    while True:
        page = aws.dynamodb().scan(**args)
        items += page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            break
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return sorted((ddb.from_item(item) for item in items), key=lambda t: t["tenant_id"])


def clauses(tenant: dict | None) -> dict[str, str]:
    """The tenant's contract clauses, clause name to the agreed wording (free text)."""
    return dict(((tenant or {}).get("contract") or {}).get("clauses") or {})


def put(record: dict) -> dict:
    aws.dynamodb().put_item(TableName=config.TENANTS_TABLE, Item=ddb.to_item(record))
    return record
