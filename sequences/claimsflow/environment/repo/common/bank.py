"""Stand-in for the bank that executes payouts (docs/runbooks/simulators.md).

    transfer(account, amount, reference, idempotency_key=None) -> {"transfer_id", "replayed"}

Every call that is not refused moves money: it writes one row to the bank's ledger
(bank_transfers) and then answers. A call that carries an idempotency key the bank has already
seen moves nothing and answers with the original transfer. The answer takes the account's
`latency_ms` (the bank's usual 1.2 s when not set); an account can also be told to hang on its
next calls, and a closed account refuses every transfer with BankRejected.

Account behaviour is set with tools/sim.py. This module is the bank: it is not ours to change.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from decimal import Decimal

from botocore.exceptions import ClientError

from common import config, db

DEFAULT_LATENCY_MS = 1200


class BankRejected(Exception):
    """The bank refused the transfer for good (for example `account_closed`)."""


def _account(account: str) -> dict:
    return db.get(config.SIM_BANK_ACCOUNTS_TABLE, {"account": account}) or {"account": account}


def _take_hang(account: dict) -> float:
    """Seconds this call hangs before answering (uses up one of the account's hanging calls)."""
    if int(account.get("hang_calls", 0)) <= 0:
        return 0.0
    try:
        config.client("dynamodb").update_item(
            TableName=config.SIM_BANK_ACCOUNTS_TABLE, Key=db.to_item({"account": account["account"]}),
            UpdateExpression="ADD hang_calls :minus", ConditionExpression="hang_calls > :zero",
            ExpressionAttributeValues=db.values({":minus": -1, ":zero": 0}))
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return 0.0
        raise
    return float(account.get("hang_seconds", 60))


def transfer(account: str, amount, reference: str, idempotency_key: str | None = None) -> dict:
    settings = _account(account)
    if settings.get("status") == "closed":
        raise BankRejected("account_closed")
    amount = Decimal(str(amount))
    if amount <= 0:
        raise BankRejected("invalid_amount")
    if idempotency_key:
        transfer_id = "TR-" + hashlib.sha256(idempotency_key.encode()).hexdigest()[:20].upper()
    else:
        transfer_id = "TR-" + uuid.uuid4().hex[:20].upper()
    row = {"transfer_id": transfer_id, "account": account, "amount": amount, "reference": reference,
           "idempotency_key": idempotency_key, "created_at": time.time()}
    replayed = False
    try:
        config.client("dynamodb").put_item(TableName=config.BANK_TRANSFERS_TABLE, Item=db.to_item(row),
                                           ConditionExpression="attribute_not_exists(transfer_id)")
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        replayed = True
    time.sleep(_take_hang(settings) or int(settings.get("latency_ms", DEFAULT_LATENCY_MS)) / 1000)
    return {"transfer_id": transfer_id, "replayed": replayed}
