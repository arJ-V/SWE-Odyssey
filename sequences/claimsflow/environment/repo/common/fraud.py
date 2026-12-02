"""Fraud bands: which band a score falls in, from rules/fraud_bands.csv."""

from __future__ import annotations

import csv
from decimal import Decimal
from functools import lru_cache

from common import config


@lru_cache(maxsize=1)
def bands() -> list[tuple[str, Decimal, Decimal | None]]:
    rows = []
    with open(config.ROOT / "rules" / "fraud_bands.csv", newline="") as handle:
        for row in csv.DictReader(handle):
            high = (row["score_to"] or "").strip()
            rows.append((row["band"].strip(), Decimal(row["score_from"]), Decimal(high) if high else None))
    return rows


def band(score) -> str | None:
    """The band of a fraud score, or None when there is no score."""
    if score is None:
        return None
    value = Decimal(str(score))
    for name, low, high in bands():
        if value >= low and (high is None or value < high):
            return name
    return None
