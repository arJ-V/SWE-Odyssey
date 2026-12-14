"""Merchants and their merchant accounts (`merchants`, written by onboarding through the console).

A merchant record holds its name, status, home time zone, onboarding channel (sales or self-serve)
and its merchant accounts with their currency. The ledger knows a merchant account from its first
posting; the record says what the merchant signed up for.
"""

from __future__ import annotations

from common import aws, settings
from common.ledger_write import from_item


def get(merchant_id: str) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=settings.MERCHANTS_TABLE, Key={"merchant_id": {"S": merchant_id}},
                                          ConsistentRead=True).get("Item")
    return from_item(item) if item else None


def all_merchants() -> list[dict]:
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": settings.MERCHANTS_TABLE}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: row["merchant_id"])


def account_ids(merchant: dict) -> list[str]:
    return [account["account_id"] for account in merchant.get("accounts") or []]


def owner_of(account_id: str, merchants: list[dict] | None = None) -> dict | None:
    """The merchant whose record lists the merchant account."""
    for merchant in merchants if merchants is not None else all_merchants():
        if account_id in account_ids(merchant):
            return merchant
    return None
