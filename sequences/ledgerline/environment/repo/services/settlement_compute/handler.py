"""ll-settlement-compute: the first step of SettlementMachine (docs/adr/0012-settlement.md).

Input   {"merchant_id": "mer-example", "through": "2026-01-18"}
Output  {"merchant_id", "through", "nets": [{"account_id", "currency", "net"}, ...]}

The net of a merchant account is what its pending ledger account still owes the merchant for the
period: the pending entries of the settled transaction types posted up to the end of `through`
(UTC), together with every earlier settlement entry, which takes out what was already moved. It
is computed from the entries, never from the balance, which also holds whatever was posted after
the period. Accounts with nothing to settle are left out.
"""

from __future__ import annotations

import logging
import re

from common import accounts, ledger_read, ledger_write, terms

log = logging.getLogger()
log.setLevel(logging.INFO)

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Transaction types whose pending entries settlement moves to payable.
SETTLED_TXN_TYPES = ("capture", "settlement")


class InvalidSettlementRequest(Exception):
    pass


def net_of(account_id: str, through: str) -> int:
    pending = accounts.ledger_account(account_id, "merchant_pending")
    return sum(ledger_write.signed(entry) for entry in ledger_read.entries(pending)
               if entry["txn_type"] in SETTLED_TXN_TYPES
               and (entry["txn_type"] == "settlement" or entry["posted_at"][:10] <= through))


def lambda_handler(event, context):
    merchant_id, through = event.get("merchant_id"), event.get("through")
    if not accounts.valid_id(merchant_id) or not isinstance(through, str) or not _DATE.match(through):
        raise InvalidSettlementRequest("merchant_id and through (YYYY-MM-DD) are required")
    currency = terms.currency_of(merchant_id)
    nets = []
    for row in ledger_read.balance_rows():
        if row.get("merchant_id") != merchant_id or row.get("role") != "merchant_pending":
            continue
        net = net_of(row["account"], through)
        if net > 0:
            nets.append({"account_id": row["account"], "currency": currency, "net": net})
    nets.sort(key=lambda item: item["account_id"])
    log.info("settlement of %s through %s: %s", merchant_id, through, nets)
    return {"merchant_id": merchant_id, "through": through, "nets": nets}
