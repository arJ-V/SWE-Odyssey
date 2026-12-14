"""The processing fee on a captured amount, as a merchant's terms set it (ADR-0010).

A merchant's terms (`merchant_terms`, written through the console) give the fee in basis points
of the gross, with an optional minimum and an optional cap per payment. The fee never exceeds
the payment.
"""

from __future__ import annotations

from common import money


def fee_for(gross: int, terms: dict) -> int:
    """The fee on `gross` minor units under `terms` (fee_bps, fee_min, fee_cap)."""
    fee = money.bps_of(gross, int(terms.get("fee_bps", 0)))
    if terms.get("fee_min"):
        fee = max(fee, int(terms["fee_min"]))
    if terms.get("fee_cap") is not None:
        fee = min(fee, int(terms["fee_cap"]))
    return min(fee, gross)
