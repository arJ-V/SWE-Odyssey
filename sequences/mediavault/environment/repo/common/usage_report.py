"""The usage report's one write to the catalog: a tenant's `used_bytes`.

The nightly usage report (services/billing, `nightly`; docs/runbooks/billing.md) adds up what each
tenant's asset records hold and writes the total here, with the time of the report as
`usage_reported_at`. Nothing else of the tenant record is touched, and a tenant that is gone is not
created again.

This is the one module that writes `used_bytes` for the report (ADR 0003: writes to tables belong in
`common/`). The tenant console never writes it (common/audit.py, PROTECTED).
"""

from __future__ import annotations

from botocore.exceptions import ClientError

from common import aws, config, ddb


def record(tenant_id: str, used_bytes: int, reported_at: int) -> bool:
    """Set the tenant's `used_bytes` from a report made at `reported_at`. False when the tenant is gone."""
    try:
        aws.dynamodb().update_item(
            TableName=config.TENANTS_TABLE, Key={"tenant_id": {"S": tenant_id}},
            UpdateExpression="SET #u = :used, #at = :at", ConditionExpression="attribute_exists(#t)",
            ExpressionAttributeNames={"#u": "used_bytes", "#at": "usage_reported_at", "#t": "tenant_id"},
            ExpressionAttributeValues={":used": ddb.value(int(used_bytes)), ":at": ddb.value(int(reported_at))})
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True
