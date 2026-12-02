"""Load the seed catalogue: products, price rows and the cache items that serve them."""

import time
from concurrent.futures import ThreadPoolExecutor

from common import clients, clock, config, pricing, regions

import seed_catalogue

MARKER = "seed"
BATCH = 25
WRITERS = 4


def _write(table: str, items: list[dict]) -> int:
    dynamodb = clients.resource()

    def send(chunk: list[dict]) -> None:
        pending = {table: [{"PutRequest": {"Item": item}} for item in chunk]}
        while pending:
            pending = dynamodb.batch_write_item(RequestItems=pending).get("UnprocessedItems") or {}

    chunks = [items[start:start + BATCH] for start in range(0, len(items), BATCH)]
    with ThreadPoolExecutor(max_workers=WRITERS) as pool:
        list(pool.map(send, chunks))
    return len(items)


def run(event: dict) -> dict:
    settings = clients.table(config.SETTINGS)
    marker = settings.get_item(Key={"name": MARKER}, ConsistentRead=True).get("Item")
    if marker and not event.get("force"):
        return {"seeded": False, "reason": f"already seeded at {marker['at']}"}
    stamp = clock.iso()
    products = seed_catalogue.products(stamp)
    rows = seed_catalogue.price_rows()
    rows_by_sku: dict[str, list[dict]] = {}
    for row in rows:
        rows_by_sku.setdefault(row["sku"], []).append(row)
    cache_items = []
    for product in products:
        for region in regions.REGIONS:
            row = pricing.current(rows_by_sku.get(product["sku"], []), region)
            if row is not None:
                cache_items.append(pricing.cache_item(product["sku"], region, row, stamp))
            else:
                cache_items.append(pricing.fallback_item(product["sku"], region, product["list_price"], stamp))
    started = time.monotonic()
    counts = {
        "products": _write(config.PRODUCTS, products),
        "prices": _write(config.PRICES, rows),
        "price_cache": _write(config.PRICE_CACHE, cache_items),
    }
    seconds = int(time.monotonic() - started)
    settings.put_item(Item={"name": MARKER, "at": stamp, "seconds": seconds, **counts})
    return {"seeded": True, "seconds": seconds, **counts}
