"""Read access to the ledger tables for services and tools."""

from __future__ import annotations

from common import aws, settings
from common.ledger_write import from_item


def entries(account_id: str) -> list[dict]:
    """Every entry of one ledger account, in sequence order."""
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": settings.ENTRIES_TABLE, "KeyConditionExpression": "account_id = :a",
                     "ExpressionAttributeValues": {":a": {"S": account_id}}, "ConsistentRead": True}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.query(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return out


def balance_row(account_id: str) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=settings.BALANCES_TABLE, Key={"account_id": {"S": account_id}},
                                          ConsistentRead=True).get("Item")
    return from_item(item) if item else None


def balance_rows() -> list[dict]:
    """Every row of `balances` (one per ledger account)."""
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": settings.BALANCES_TABLE}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: row["account_id"])


def transaction(txn_ref: str) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=settings.TRANSACTIONS_TABLE, Key={"txn_ref": {"S": txn_ref}},
                                          ConsistentRead=True).get("Item")
    return from_item(item) if item else None
