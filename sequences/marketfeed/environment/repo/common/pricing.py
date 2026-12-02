"""Pricing precedence: which price is in force for a SKU in a region.

The rules are in docs/pricing-precedence.md. Everything that needs "the current price" (the
projector, the cache rebuild, feedctl show-price) calls current() here with the SKU's rows.
"""

from __future__ import annotations

from boto3.dynamodb.conditions import Key

from common import keys, regions


def load_rows(prices_table, sku: str) -> list[dict]:
    """Every price row of a SKU, in key order."""
    rows: list[dict] = []
    args = {"KeyConditionExpression": Key("sku").eq(sku)}
    while True:
        page = prices_table.query(**args)
        rows += page["Items"]
        if "LastEvaluatedKey" not in page:
            return rows
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def rows_for_scope(rows: list[dict], scope: str) -> list[dict]:
    prefix = keys.scope_prefix(scope)
    return [row for row in rows if row["sk"].startswith(prefix)]


def has_regional_row(rows: list[dict], region: str) -> bool:
    return bool(rows_for_scope(rows, region))


def current(rows: list[dict], region: str) -> dict | None:
    """The row in force for `region`: the newest row of the region, or failing that the newest
    base row. None when the SKU has neither."""
    for scope in (region, regions.BASE):
        candidates = rows_for_scope(rows, scope)
        if candidates:
            return max(candidates, key=lambda row: row["sk"])
    return None


def cache_item(sku: str, region: str, row: dict, updated_at: str) -> dict:
    """The price_cache item that serves `row` as the current price of (sku, region)."""
    return {
        "sku": sku,
        "region": region,
        "amount": int(row["amount"]),
        "effective_at": row["effective_at"],
        "source_key": row["sk"],
        "source": row.get("source", "api"),
        "updated_at": updated_at,
    }


def fallback_item(sku: str, region: str, list_price: int, updated_at: str) -> dict:
    """The cache item for a SKU without price rows: the product's list price."""
    return {
        "sku": sku,
        "region": region,
        "amount": int(list_price),
        "effective_at": 0,
        "source_key": "list_price",
        "source": "list_price",
        "updated_at": updated_at,
    }
