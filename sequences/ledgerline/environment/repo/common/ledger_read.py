"""Read access to the ledger tables for services and tools."""

from __future__ import annotations

from common import aws, settings
from common.ledger_write import from_item


def _query_all(**arguments) -> list[dict]:
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.query(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return out


def entries(account_id: str, *, since_seq: int | None = None) -> list[dict]:
    """Every entry of one ledger account, in sequence order (from `since_seq` on, when given)."""
    arguments = {"TableName": settings.ENTRIES_TABLE, "KeyConditionExpression": "account_id = :a",
                 "ExpressionAttributeValues": {":a": {"S": account_id}}, "ConsistentRead": True}
    if since_seq is not None:
        arguments["KeyConditionExpression"] += " AND seq >= :s"
        arguments["ExpressionAttributeValues"][":s"] = {"N": str(since_seq)}
    return _query_all(**arguments)


def entry(account_id: str, seq: int) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=settings.ENTRIES_TABLE,
                                          Key={"account_id": {"S": account_id}, "seq": {"N": str(seq)}},
                                          ConsistentRead=True).get("Item")
    return from_item(item) if item else None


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


def transactions_for_account(account_id: str, since: str | None = None, until: str | None = None) -> list[dict]:
    """The transactions of a merchant account (index by_account), oldest first; `since`/`until` are
    ISO timestamps or dates compared with posted_at."""
    condition, values = "account_id = :a", {":a": {"S": account_id}}
    if since and until:
        condition += " AND posted_at BETWEEN :s AND :u"
        values.update({":s": {"S": since}, ":u": {"S": until + "~"}})
    elif since:
        condition += " AND posted_at >= :s"
        values[":s"] = {"S": since}
    elif until:
        condition += " AND posted_at <= :u"
        values[":u"] = {"S": until + "~"}
    return _query_all(TableName=settings.TRANSACTIONS_TABLE, IndexName=settings.TRANSACTIONS_BY_ACCOUNT,
                      KeyConditionExpression=condition, ExpressionAttributeValues=values)


def transactions_for_processor_ref(processor_ref: str) -> list[dict]:
    """The transactions that carry the processor's charge id (index by_processor_ref)."""
    return _query_all(TableName=settings.TRANSACTIONS_TABLE, IndexName=settings.TRANSACTIONS_BY_PROCESSOR_REF,
                      KeyConditionExpression="processor_ref = :p", ExpressionAttributeValues={":p": {"S": processor_ref}})


def txn_entries(txn: dict) -> list[dict]:
    """The entries of one transaction: every leg on the ledger accounts of its merchant account."""
    from common import accounts
    account_id = txn["account_id"]
    found = []
    family = sorted(accounts.family(account_id).values()) if accounts.valid_id(account_id) else []
    for ledger_account in family:
        found += [e for e in entries(ledger_account) if e["txn_ref"] == txn["txn_ref"]]
    return found
