"""Change records of the prices table -> price_cache."""

from boto3.dynamodb.types import TypeDeserializer
from botocore.exceptions import ClientError

from common import cache, clients, clock, config, log, pricing, regions

_deserializer = TypeDeserializer()


def _plain(image: dict) -> dict:
    return {name: _deserializer.deserialize(value) for name, value in image.items()}


def process(records: list[dict]) -> dict:
    applied = skipped = 0
    for record in records:
        try:
            applied += apply(record)
        except ClientError as exc:
            skipped += 1
            log.emit("cache_write_failed", keys=record["dynamodb"].get("Keys"),
                     error=exc.response.get("Error", {}).get("Code"))
    log.emit("stream_batch", records=len(records), applied=applied, skipped=skipped)
    return {"records": len(records), "applied": applied, "skipped": skipped}


def apply(record: dict) -> int:
    """Bring the cache in line with one change record. Returns the number of cache items written."""
    sku = _plain(record["dynamodb"]["Keys"])["sku"]
    if record["eventName"] == "REMOVE":
        return refresh(sku)
    row = _plain(record["dynamodb"]["NewImage"])
    if row["region"] != regions.BASE:
        targets = [row["region"]]
    else:
        rows = pricing.load_rows(clients.table(config.PRICES), sku)
        targets = [region for region in regions.REGIONS if not pricing.has_regional_row(rows, region)]
    stamp = clock.iso()
    for region in targets:
        cache.put(pricing.cache_item(sku, region, row, stamp))
    return len(targets)


def refresh(sku: str) -> int:
    """Recompute the cache items of a SKU from its rows; a SKU without rows is served from the
    product's list price."""
    rows = pricing.load_rows(clients.table(config.PRICES), sku)
    stamp = clock.iso()
    written = 0
    product = None
    for region in regions.REGIONS:
        row = pricing.current(rows, region)
        if row is not None:
            cache.put(pricing.cache_item(sku, region, row, stamp))
            written += 1
            continue
        if product is None:
            product = clients.table(config.PRODUCTS).get_item(Key={"sku": sku}).get("Item") or {}
        if "list_price" in product:
            cache.put(pricing.fallback_item(sku, region, product["list_price"], stamp))
            written += 1
        else:
            cache.delete(sku, region)
    return written
