"""Money (ADR-0002).

An amount is an integer number of minor units (cents for USD) everywhere: in requests, on the
queue, in the ledger, in events. Converting between minor units and decimal amounts, rounding
and formatting happen in this module and nowhere else; the verify gate rejects that arithmetic
anywhere else in the repository. The currencies we trade in are listed in
contracts/currencies.yaml.
"""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal

from common import registry

DEFAULT_CURRENCY = "USD"
_CENT = Decimal("0.01")


def currencies() -> dict:
    return registry.load_yaml("currencies.yaml")["currencies"]


def exponent(currency: str = DEFAULT_CURRENCY) -> int:
    """How many decimal places the currency's minor unit has."""
    return int(currencies()[currency]["exponent"])


def is_minor(value) -> bool:
    """True for a value that can be an amount in minor units: an integer, not a bool, not a float."""
    return isinstance(value, int) and not isinstance(value, bool)


def to_major(minor: int) -> Decimal:
    """Minor units as a decimal amount (1250 -> Decimal('12.50'))."""
    if not is_minor(minor):
        raise TypeError(f"amount in minor units must be an integer, got {minor!r}")
    return Decimal(minor) * _CENT


def to_minor(major: Decimal) -> int:
    """A decimal amount as minor units; refuses an amount finer than the minor unit."""
    scaled = Decimal(major) / _CENT
    if scaled != scaled.to_integral_value():
        raise ValueError(f"{major} is finer than the minor unit")
    return int(scaled)


def round_major(major: Decimal) -> Decimal:
    """Round a decimal amount to the minor unit, half to even."""
    return Decimal(major).quantize(_CENT, rounding=ROUND_HALF_EVEN)


def parse_major(text: str) -> int:
    """'12.50' -> 1250."""
    return to_minor(Decimal(str(text).strip()))


def format_minor(minor: int) -> str:
    """1250 -> '12.50'; -5 -> '-0.05'."""
    return str(to_major(minor).quantize(_CENT))


def bps_of(minor: int, bps: int) -> int:
    """`bps` basis points of an amount in minor units, rounded half to even (1000 at 90 bps -> 9)."""
    if not is_minor(minor) or not is_minor(bps):
        raise TypeError("bps_of takes integers")
    return int((Decimal(minor) * Decimal(bps) / Decimal(10000)).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def share_of(minor: int, part: int, whole: int) -> int:
    """minor * part / whole in minor units, rounded half to even (a pro-rata share)."""
    if whole <= 0:
        raise ValueError("whole must be positive")
    return int((Decimal(minor) * Decimal(part) / Decimal(whole)).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def max_capture_minor(currency: str = DEFAULT_CURRENCY) -> int:
    """The largest single capture we accept, in minor units."""
    return parse_major(currencies()[currency]["max_capture"])
