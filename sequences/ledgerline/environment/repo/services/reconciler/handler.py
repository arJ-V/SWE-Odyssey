"""ll-reconciler: checks that every ledger account's balance is the sum of its entries.

Runs every five minutes over all ledger accounts, and on demand:

    {}                                              every ledger account
    {"account": "kestrel-main"}                     the ledger accounts of one merchant account
    {"accounts": ["kestrel-main.pending", ...]}     the ledger accounts named

A difference becomes a finding in recon_findings (one per ledger account). The answer lists the
findings of this run.
"""

from __future__ import annotations

import logging

import findings
from common import accounts, ledger_read, ledger_write, money

log = logging.getLogger()
log.setLevel(logging.INFO)

# Entry types the reconciler adds up.
RECONCILED_TXN_TYPES = ("capture",)
# Differences up to one cent are put down to rounding and not reported.
TOLERANCE = money.parse_major("0.01")


def check(account_id: str) -> dict | None:
    row = ledger_read.balance_row(account_id)
    if row is None:
        return None
    balance = int(row.get("balance", 0))
    entries_sum = sum(ledger_write.signed(entry) for entry in ledger_read.entries(account_id)
                      if entry["txn_type"] in RECONCILED_TXN_TYPES)
    difference = balance - entries_sum
    if abs(difference) <= TOLERANCE:
        return None
    return {"account_id": account_id, "balance": balance, "entries_sum": entries_sum, "difference": difference}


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
