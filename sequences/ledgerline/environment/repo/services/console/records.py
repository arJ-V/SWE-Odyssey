"""Writing a merchant record from the console's lifecycle jobs.

A record in `merchants` is changed by onboarding (created once) and by the lifecycle jobs
(status, KYC review, accounts). Two operators can work on the same merchant at once, so every
change is conditional on the record being the one the job read: `record_version` counts the
changes (a record onboarding wrote has none yet). The record and its audit entry are written in
one transaction, so the audit never misses a change and never shows one that did not happen.
"""

from __future__ import annotations

from botocore.exceptions import ClientError

from audit import Invalid, record_op
from common import aws, console_jobs, merchants, settings, timeutil
from common.ledger_write import to_item


def load(merchant_id) -> dict:
    """The merchant's record, read consistently; 404 when there is none."""
    if not isinstance(merchant_id, str) or not merchant_id:
        raise Invalid(400, "invalid_request", "merchant_id is required")
    found = merchants.get(merchant_id)
    if found is None:
        raise Invalid(404, "unknown_merchant", merchant_id)
    return found


def save(operator: str, before: dict, after: dict, action: str, detail: dict, at: str | None = None) -> dict:
    """Write `after` in place of `before` (409 `changed_meanwhile` if somebody else wrote it since)
    with one audit entry. Returns the record as written."""
    at = at or timeutil.now_iso()
    version = before.get("record_version")
    written = dict(after, record_version=int(version or 0) + 1, updated_at=at, updated_by=operator)
    if version is None:
        condition = {"ConditionExpression": "attribute_exists(merchant_id) AND attribute_not_exists(record_version)"}
    else:
        condition = {"ConditionExpression": "record_version = :v", "ExpressionAttributeValues": to_item({":v": version})}
    try:
        aws.client("dynamodb").transact_write_items(TransactItems=[
            {"Put": dict({"TableName": settings.MERCHANTS_TABLE, "Item": to_item(written)}, **condition)},
            record_op(operator, console_jobs.subject(before["merchant_id"]), action, detail, at),
        ])
    except ClientError as exc:
        if aws.error_code(exc) in ("TransactionCanceledException", "ConditionalCheckFailedException"):
            raise Invalid(409, "changed_meanwhile", f"{before['merchant_id']} was changed by someone else; read it "
                                                    "again and repeat the change if it still applies") from None
        raise
    return written
