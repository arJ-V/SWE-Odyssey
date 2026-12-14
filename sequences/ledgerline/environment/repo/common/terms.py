"""Merchant terms (ADR-0010): pricing and contract, as finance, sales and legal keep them.

The console (`ll-console`, AdminAPI) is the only writer of `merchant_terms`. Onboarding writes the
standard terms of contracts/default_terms.yaml; sales and finance change pricing for contracted
merchants; legal records contract clauses as they are worded in the signed agreement. Code reads
the structured fields (`fee_bps`, `fee_min`, `fee_cap`, `dispute_fee`, `currency`,
`payout_schedule`); `contract` is kept as legal wrote it.
"""

from __future__ import annotations

import time

from common import aws, registry, settings
from common.ledger_write import from_item

_cache: dict[str, tuple[float, dict | None]] = {}
CACHE_SECONDS = 30.0


class NoTerms(LookupError):
    """The merchant has no terms: it was never onboarded."""


def defaults() -> dict:
    return dict(registry.load_yaml("default_terms.yaml")["terms"])


def lookup(merchant_id: str, *, fresh: bool = False) -> dict | None:
    known = _cache.get(merchant_id)
    if known and not fresh and time.monotonic() - known[0] < CACHE_SECONDS:
        return known[1]
    item = aws.client("dynamodb").get_item(TableName=settings.TERMS_TABLE, Key={"merchant_id": {"S": merchant_id}},
                                          ConsistentRead=True).get("Item")
    terms = from_item(item) if item else None
    _cache[merchant_id] = (time.monotonic(), terms)
    return terms


def for_merchant(merchant_id: str) -> dict:
    """The merchant's terms; NoTerms when it has none."""
    terms = lookup(merchant_id)
    if terms is None:
        raise NoTerms(merchant_id)
    return terms


def currency_of(merchant_id: str) -> str:
    terms = lookup(merchant_id)
    return (terms or {}).get("currency") or "USD"


def all_terms() -> list[dict]:
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": settings.TERMS_TABLE}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: row["merchant_id"])
