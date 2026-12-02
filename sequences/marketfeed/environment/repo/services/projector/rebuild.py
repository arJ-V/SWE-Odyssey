"""`feedctl cache rebuild`: recompute price_cache from the prices table."""

from common import cache, clients, clock, config, log, pricing, regions


def run(event: dict) -> dict:
    rows_by_sku: dict[str, list[dict]] = {}
    for row in clients.table(config.PRICES).scan()["Items"]:
        rows_by_sku.setdefault(row["sku"], []).append(row)
    list_prices = {
        product["sku"]: product["list_price"]
        for product in clients.table(config.PRODUCTS).scan(ProjectionExpression="sku, list_price")["Items"]
        if "list_price" in product
    }
    stamp = clock.iso()
    written = 0
    with cache.table().batch_writer() as writer:
        for sku in sorted(set(rows_by_sku) | set(list_prices)):
            for region in regions.REGIONS:
                row = pricing.current(rows_by_sku.get(sku, []), region)
                if row is not None:
                    writer.put_item(Item=pricing.cache_item(sku, region, row, stamp))
                elif sku in list_prices:
                    writer.put_item(Item=pricing.fallback_item(sku, region, list_prices[sku], stamp))
                else:
                    continue
                written += 1
    result = {"skus": len(set(rows_by_sku) | set(list_prices)), "written": written}
    log.emit("cache_rebuild", **result)
    return result
