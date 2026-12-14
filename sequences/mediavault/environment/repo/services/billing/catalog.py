"""Reading tenants and their assets for the report, a page at a time and only what it needs.

Asset records are queried per tenant with a projection built from the registry: the state, the
original's size, the sizes of renditions and every kind's catalog field. Client metadata, which can
be most of a record, is never read. Tenants are read with a scan of the `tenants` table, which is
small (one item per customer).
"""

from __future__ import annotations

from common import aws, config, ddb, profiles

TENANT_FIELDS = ("tenant_id", "name", "plan", "quota_bytes", "used_bytes", "usage_reported_at")
PAGE = 500


def asset_fields(registry: dict[str, dict] | None = None) -> list[str]:
    registry = profiles.load_all() if registry is None else registry
    fields = [profile["catalog_field"] for _, profile in sorted(registry.items())]
    return list(dict.fromkeys(["asset_id", "state", "size_bytes", "rendition_sizes", *fields]))


def _projection(fields) -> tuple[str, dict]:
    names = {f"#p{i}": name for i, name in enumerate(fields)}
    return ", ".join(names), names


def tenants() -> list[dict]:
    """Every tenant, sorted by id."""
    expression, names = _projection(TENANT_FIELDS)
    args = dict(TableName=config.TENANTS_TABLE, ProjectionExpression=expression, ExpressionAttributeNames=names)
    found: list[dict] = []
    while True:
        page = aws.dynamodb().scan(**args)
        found += [ddb.from_item(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            break
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return sorted(found, key=lambda t: t["tenant_id"])


def tenant(tenant_id: str) -> dict | None:
    expression, names = _projection(TENANT_FIELDS)
    item = aws.dynamodb().get_item(TableName=config.TENANTS_TABLE, Key={"tenant_id": {"S": tenant_id}},
                                   ProjectionExpression=expression, ExpressionAttributeNames=names).get("Item")
    return ddb.from_item(item)


def assets_of(tenant_id: str, registry: dict[str, dict]):
    """The tenant's asset records (the report's attributes only), a page at a time."""
    expression, names = _projection(asset_fields(registry))
    names["#t"] = "tenant_id"
    args = dict(TableName=config.ASSETS_TABLE, KeyConditionExpression="#t = :t",
                ExpressionAttributeValues={":t": {"S": tenant_id}}, ExpressionAttributeNames=names,
                ProjectionExpression=expression, Limit=PAGE)
    while True:
        page = aws.dynamodb().query(**args)
        for item in page.get("Items", []):
            yield ddb.from_item(item)
        if "LastEvaluatedKey" not in page:
            return
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
