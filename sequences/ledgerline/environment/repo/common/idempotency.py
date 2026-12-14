"""Idempotency records (ADR-0003).

A request is identified by `{merchant_id}:{client_ref}`. The record of a posted request holds
the request as the poster received it and the result of posting it, including the entries as
written. Records are kept for the retention period (`expires_at`, the table's TTL attribute);
within the deduplication window a repeat of the request is answered from its record.
"""

from __future__ import annotations

from common import aws, settings, timeutil
from common.ledger_write import from_item, to_item


def key_for(request: dict) -> str:
    return f"{request['merchant_id']}:{request['client_ref']}"


def get(key: str) -> dict | None:
    """The record stored under `key`, whatever its age, or None."""
    item = aws.client("dynamodb").get_item(TableName=settings.IDEMPOTENCY_TABLE, Key={"key": {"S": key}},
                                          ConsistentRead=True).get("Item")
    return from_item(item) if item else None


def lookup(key: str) -> dict | None:
    """The record for `key` if the request was handled within the deduplication window, or None."""
    record = get(key)
    if not record:
        return None
    if timeutil.epoch_of(record["created_at"]) + settings.dedup_window_seconds() <= timeutil.epoch():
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
        "expires_at": timeutil.epoch() + settings.retention_days() * 86400,
    }
    aws.client("dynamodb").put_item(TableName=settings.IDEMPOTENCY_TABLE, Item=to_item(record))
    return record


def guarded_put(key: str, request: dict, result: dict, status: str = "posted") -> dict:
    """A Put operation for a ledger transaction (ledger_write.post's extra_ops) that records the request
    only if its key is new. Used where a caller must know, inside the commit, that it is the first."""
    record = {
        "key": key, "merchant_id": request["merchant_id"], "account_id": request["account_id"],
        "txn_type": request["txn_type"], "txn_ref": request["txn_ref"], "status": status, "request": request,
        "result": result, "created_at": timeutil.now_iso(),
        "expires_at": timeutil.epoch() + settings.retention_days() * 86400,
    }
    return {"Put": {"TableName": settings.IDEMPOTENCY_TABLE, "Item": to_item(record),
                    "ConditionExpression": "attribute_not_exists(#k)", "ExpressionAttributeNames": {"#k": "key"}}}
