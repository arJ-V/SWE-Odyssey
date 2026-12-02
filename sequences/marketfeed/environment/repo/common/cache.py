"""Reads and writes of the price cache (docs/adr/0005-derived-cache.md)."""

from __future__ import annotations

from common import clients, config


def table():
    return clients.table(config.PRICE_CACHE)


def get(sku: str, region: str) -> dict | None:
    return table().get_item(Key={"sku": sku, "region": region}).get("Item")


def put(item: dict) -> None:
    table().put_item(Item=item)


def delete(sku: str, region: str) -> None:
    table().delete_item(Key={"sku": sku, "region": region})
