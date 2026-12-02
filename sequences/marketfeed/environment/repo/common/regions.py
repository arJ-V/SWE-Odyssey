"""Sales regions.

A price row belongs to one region or to BASE ("*"), the price for every region that has no row
of its own. The cache holds one item per SKU and concrete region.
"""

BASE = "*"
REGIONS = ("us", "eu", "jp")
ALL = (BASE,) + REGIONS


def is_region(value: str) -> bool:
    return value in REGIONS


def is_scope(value: str) -> bool:
    """A region or the base scope."""
    return value in ALL
