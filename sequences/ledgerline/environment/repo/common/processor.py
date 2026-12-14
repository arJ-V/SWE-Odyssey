"""The card processor's side of a payment (docs/adr/0017-processor-integration.md).

The processor knows a payment by its charge id (`ch_...`), which merchants' checkouts send as
`processor_ref` with the capture; the ledger keeps it on the capture's transaction row and
entries (index by_processor_ref). Settlement reports and notifications from the processor name
charges, never our references.
"""

from __future__ import annotations

from common import ledger_read


def capture_for_charge(charge_id: str) -> dict | None:
    """The capture transaction of a processor charge, or None when the ledger has none."""
    for txn in ledger_read.transactions_for_processor_ref(charge_id):
        if txn.get("txn_type") == "capture":
            return txn
    return None
