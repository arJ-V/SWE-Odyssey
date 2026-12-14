"""Payout holds (ADR-0011): finance and risk stop a merchant's payouts until they lift the hold.

A hold names its merchant, who placed it (`placed_by`, the team), when, the case it belongs to
(`case`, free form: a finance ticket, an incident, a risk review) and the reason in the words of
whoever placed it. `active` is true until the hold is lifted. Every change is kept in `history`
and in the console audit log. ll-payouts pays no merchant with an active hold.
"""

from __future__ import annotations

from common import aws, settings
from common.ledger_write import from_item


def get(hold_id: str) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=settings.HOLDS_TABLE, Key={"hold_id": {"S": hold_id}},
                                          ConsistentRead=True).get("Item")
    return from_item(item) if item else None


def for_merchant(merchant_id: str) -> list[dict]:
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": settings.HOLDS_TABLE, "IndexName": settings.HOLDS_BY_MERCHANT,
                     "KeyConditionExpression": "merchant_id = :m", "ExpressionAttributeValues": {":m": {"S": merchant_id}}}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.query(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return out


def active_for(merchant_id: str) -> list[dict]:
    return [hold for hold in for_merchant(merchant_id) if hold.get("active")]


def all_holds() -> list[dict]:
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": settings.HOLDS_TABLE}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: (row["merchant_id"], row["placed_at"]))
