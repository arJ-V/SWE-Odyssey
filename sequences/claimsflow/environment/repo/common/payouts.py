"""Payouts: their identity and the queue they travel on (docs/adr/0004-payout-identity.md).

A payout is identified by `<claim_id>:<payout_seq>`. That identity is the key of its row in the
payouts table and travels in the message body. Messages for one policy share a message group, so
a policy's payouts are handled one at a time and in order.
"""

from __future__ import annotations

import json
from decimal import Decimal

from common import config, db


def payout_id(claim_id: str, payout_seq: int) -> str:
    return f"{claim_id}:{int(payout_seq)}"


def enqueue(claim_id: str, payout_seq: int, policy_id: str, amount) -> str:
    """Put a payout on the queue. Returns the payout id."""
    identity = payout_id(claim_id, payout_seq)
    body = {"payout_id": identity, "claim_id": claim_id, "payout_seq": int(payout_seq),
            "policy_id": policy_id, "amount": str(amount)}
    config.client("sqs").send_message(
        QueueUrl=config.queue_url(config.PAYOUTS_QUEUE), MessageBody=json.dumps(body),
        MessageGroupId=policy_id, MessageDeduplicationId=identity)
    return identity


def get(identity: str) -> dict | None:
    return db.get(config.PAYOUTS_TABLE, {"payout_id": identity})


def for_claim(claim_id: str) -> list[dict]:
    return db.query(config.PAYOUTS_TABLE, "claim_id", claim_id, index="by_claim")


def total_paid(claim_id: str) -> Decimal:
    return sum((Decimal(str(p["amount"])) for p in for_claim(claim_id) if p.get("status") == "paid"), Decimal("0"))
