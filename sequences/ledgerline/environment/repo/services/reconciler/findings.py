"""The recon_findings table: one row per ledger account that did not reconcile."""

from __future__ import annotations

from common import aws, settings, timeutil
from common.ledger_write import to_item


def record(finding: dict) -> None:
    now = timeutil.now_iso()
    aws.client("dynamodb").update_item(
        TableName=settings.FINDINGS_TABLE,
        Key={"account_id": {"S": finding["account_id"]}},
        UpdateExpression=("SET #status = :open, balance = :balance, entries_sum = :sum, difference = :difference, "
                          "last_seen_at = :now, detected_at = if_not_exists(detected_at, :now)"),
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues=to_item({":open": "open", ":balance": finding["balance"], ":sum": finding["entries_sum"],
                                           ":difference": finding["difference"], ":now": now}),
    )
