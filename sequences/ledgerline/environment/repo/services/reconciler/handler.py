"""ll-reconciler: checks that every ledger account's balance is the sum of its entries.

Runs every five minutes over all ledger accounts, and on demand:

    {}                                              every ledger account
    {"account": "example-main"}                     the ledger accounts of one merchant account
    {"accounts": ["example-main.pending", ...]}     the ledger accounts named

A difference becomes a finding in recon_findings (one per ledger account). The answer lists the
findings of this run. Findings are worked by finance (docs/runbooks/reconciliation.md).
"""

from __future__ import annotations

import logging

import findings
from common import accounts, aws, ledger_read, money, settings

log = logging.getLogger()
log.setLevel(logging.INFO)

# Differences up to one cent are put down to rounding and not reported.
TOLERANCE = money.parse_major("0.01")


def entries_sum(account_id: str) -> int:
    """Credits minus debits of the account's entries (reads only side and amount)."""
    answer = aws.client("dynamodb").query(
        TableName=settings.ENTRIES_TABLE, KeyConditionExpression="account_id = :a",
        ExpressionAttributeValues={":a": {"S": account_id}}, ProjectionExpression="side, amount", ConsistentRead=True)
    return sum(int(item["amount"]["N"]) if item["side"]["S"] == "credit" else -int(item["amount"]["N"])
               for item in answer.get("Items", []))


def check(account_id: str) -> dict | None:
    row = ledger_read.balance_row(account_id)
    if row is None:
        return None
    balance = int(row.get("balance", 0))
    total = entries_sum(account_id)
    difference = balance - total
    if abs(difference) <= TOLERANCE:
        return None
    return {"account_id": account_id, "balance": balance, "entries_sum": total, "difference": difference}


def lambda_handler(event, context):
    event = event or {}
    if event.get("accounts"):
        targets = list(event["accounts"])
    elif event.get("account"):
        targets = sorted(accounts.family(event["account"]).values())
    else:
        targets = [row["account_id"] for row in ledger_read.balance_rows()]
    found = []
    for account_id in targets:
        finding = check(account_id)
        if finding:
            findings.record(finding)
            found.append(finding)
    log.info("reconciled %d ledger accounts, %d findings", len(targets), len(found))
    return {"checked": len(targets), "findings": found}
