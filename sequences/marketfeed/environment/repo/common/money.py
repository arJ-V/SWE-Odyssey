"""Money.

Amounts are integers in minor units (cents) everywhere inside the system: in tables, in events,
in API answers. Decimal text exists only at the edges (API requests, import files) and is
converted here. See docs/adr/0001-money-minor-units.md.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

EXPONENT = 2
MAX_DIGITS = 15
_PLAIN = re.compile(r"^[0-9]{1,%d}(\.[0-9]{1,6})?$" % MAX_DIGITS)


def parse_decimal(text: str) -> Decimal:
    """A plain non-negative decimal ("19.99", "7", "0.5"). Raises ValueError for anything else:
    signs, exponents, separators, blanks, NaN."""
    if not isinstance(text, str) or not _PLAIN.match(text):
        raise ValueError(f"not a plain decimal amount: {text!r}")
    return Decimal(text)


def quantize(value: Decimal) -> int:
    """A Decimal number of minor units as an integer."""
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def to_minor(text: str) -> int:
    """Decimal text in major units to minor units: "19.99" -> 1999."""
    return quantize(parse_decimal(text).scaleb(EXPONENT))


def format_minor(amount: int) -> str:
    """Minor units to decimal text: 1999 -> "19.99"."""
    sign, amount = ("-" if amount < 0 else ""), abs(int(amount))
    return f"{sign}{amount // 10 ** EXPONENT}.{amount % 10 ** EXPONENT:0{EXPONENT}d}"
