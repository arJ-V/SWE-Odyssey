"""The platform fee on a captured amount."""

from __future__ import annotations

from decimal import Decimal

from common import money

FEE_RATE = Decimal("0.015")


def fee_for(gross: int) -> int:
    """The fee on `gross` minor units: 1.5 %, rounded half to even."""
    return money.to_minor(money.round_major(money.to_major(gross) * FEE_RATE))
