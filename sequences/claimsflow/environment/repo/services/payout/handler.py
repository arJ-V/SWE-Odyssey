"""cf-payout: pays approved claims. Triggered by the payout queue, one message at a time."""

from __future__ import annotations

import json
import logging
from decimal import Decimal

from botocore.exceptions import ClientError

from common import bank, claims, config, db, drill, policies

log = logging.getLogger()
log.setLevel(logging.INFO)


def handler(event, context):
    for record in event["Records"]:
        pay(json.loads(record["body"]))
    return {"paid": len(event["Records"])}


def pay(message: dict) -> None:
    drill.check("pay")
    claim = claims.get(message["claim_id"])
    if claim["state"] != "approved":
        log.info("%s is %s; nothing to pay", claim["claim_id"], claim["state"])
        return
    policy = policies.get(message["policy_id"])
    amount = Decimal(str(message["amount"]))
    limit = policies.limit(policy, "annual_limit")
    if limit is not None and policies.paid_this_year(policy) + amount > limit:
        claims.transition(claim["claim_id"], "denied", changes={"deny_reason": "limit_exceeded", "denied_by": "rules"},
                          detail={"reason": "limit_exceeded"})
        return

    account = claim.get("payout_account") or policy["bank_account"]
    transfer = bank.transfer(account, amount, reference=message["payout_id"])
    record(message, amount, limit, transfer["transfer_id"])
    claims.transition(claim["claim_id"], "paid", detail={"payout_id": message["payout_id"], "amount": amount})


def record(message: dict, amount: Decimal, limit: Decimal | None, transfer_id: str) -> None:
    """The payout row and the policy's paid total, in one transaction."""
    paid = policies.paid_attribute()
    update = {"TableName": config.POLICIES_TABLE, "Key": db.to_item({"policy_id": message["policy_id"]}),
              "UpdateExpression": "ADD #paid :amount", "ExpressionAttributeNames": {"#paid": paid},
              "ExpressionAttributeValues": db.values({":amount": amount})}
    if limit is not None:
        update["ConditionExpression"] = "attribute_not_exists(#paid) OR #paid <= :room"
        update["ExpressionAttributeValues"].update(db.values({":room": limit - amount}))
    row = {"payout_id": message["payout_id"], "claim_id": message["claim_id"], "payout_seq": int(message["payout_seq"]),
           "policy_id": message["policy_id"], "amount": amount, "status": "paid", "transfer_id": transfer_id,
           "paid_at": claims.now()}
    try:
        config.client("dynamodb").transact_write_items(TransactItems=[
            {"Put": {"TableName": config.PAYOUTS_TABLE, "Item": db.to_item(row)}}, {"Update": update}])
    except ClientError as exc:
        log.error("payout %s not recorded: %s", message["payout_id"], exc.response.get("CancellationReasons"))
        raise
