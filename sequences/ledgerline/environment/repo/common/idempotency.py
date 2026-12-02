"""Idempotency records (ADR-0003).

A request is identified by `{merchant_id}:{client_ref}`. The record of a posted request holds
the request as the poster received it and the result of posting it.
"""

from __future__ import annotations

from common import aws, settings, timeutil
from common.ledger_write import from_item, to_item


def key_for(request: dict) -> str:
    return f"{request['merchant_id']}:{request['client_ref']}"


def lookup(key: str) -> dict | None:
    """The live record for `key`, or None."""
    item = aws.client("dynamodb").get_item(TableName=settings.IDEMPOTENCY_TABLE, Key={"key": {"S": key}},
                                          ConsistentRead=True).get("Item")
    if not item:
        return None
    record = from_item(item)
    if int(record.get("expires_at", 0)) <= timeutil.epoch():
        return None
    return record


def remember(key: str, request: dict, result: dict, status: str = "posted") -> dict:
    record = {
        "key": key,
        "merchant_id": request["merchant_id"],
        "account_id": request["account_id"],
        "txn_type": request["txn_type"],
        "txn_ref": request["txn_ref"],
        "status": status,
        "request": request,
        "result": result,
        "created_at": timeutil.now_iso(),
        "expires_at": timeutil.epoch() + settings.dedup_window_seconds(),
    }
    aws.client("dynamodb").put_item(TableName=settings.IDEMPOTENCY_TABLE, Item=to_item(record))
    return record
