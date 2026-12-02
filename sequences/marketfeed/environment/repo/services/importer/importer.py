"""One import run: read the manifest and the CSV, write price rows, record the run."""

import csv
import io
import json

from common import clients, clock, config, keys, validation

import formats
import runs

BATCH = 25


def _object(bucket: str, key: str) -> bytes:
    return clients.client("s3").get_object(Bucket=bucket, Key=key)["Body"].read()


def to_item(row: dict, import_id: str, now: int) -> dict:
    sku = validation.sku((row.get("sku") or "").strip())
    scope = validation.scope((row.get("region") or "").strip())
    amount = int(float(row["price"]) * 100)
    if amount < 0:
        raise ValueError("negative price")
    effective_at = (row.get("effective_at") or "").strip()
    if clock.parse_iso(effective_at) > now:
        raise ValueError("effective_at in the future")
    return {
        "sku": sku,
        "sk": keys.price_sk(scope, effective_at),
        "region": scope,
        "amount": amount,
        "effective_at": effective_at,
        "source": "import",
        "import_id": import_id,
        "updated_at": clock.iso(now),
    }


def run(bucket: str, manifest_key: str) -> dict:
    import_id = manifest_key[len(config.IMPORT_PREFIX):-len(config.MANIFEST_SUFFIX)]
    manifest = json.loads(_object(bucket, manifest_key))
    started = clock.iso()
    text = _object(bucket, manifest_key[:-len(config.MANIFEST_SUFFIX)] + ".csv").decode("utf-8")
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    version = manifest.get("format_version", 1)
    problem = "unknown_format_version" if not formats.known(version) else \
        "bad_header" if formats.header_problem(version, reader.fieldnames) else None
    if problem:
        return runs.record(import_id, status="failed", reason=problem, rows=len(rows), written=0, skipped=0, failed=0,
                           errors=[], format_version=version, started_at=started)
    now = clock.now_seconds()
    items, list_prices, errors = [], {}, []
    for row in rows:
        try:
            items.append(to_item(row, import_id, now))
            if (row.get("list_price") or "").strip():
                list_prices[row["sku"].strip()] = int(float(row["list_price"]) * 100)
        except (ValueError, KeyError, TypeError) as exc:
            errors.append(str(exc))
    dynamodb = clients.resource()
    for start in range(0, len(items), BATCH):
        dynamodb.batch_write_item(RequestItems={
            config.PRICES: [{"PutRequest": {"Item": item}} for item in items[start:start + BATCH]]})
    products = clients.table(config.PRODUCTS)
    for sku, list_price in list_prices.items():
        products.update_item(Key={"sku": sku}, UpdateExpression="SET list_price = :p",
                             ExpressionAttributeValues={":p": list_price})
    return runs.record(import_id, status="completed", rows=len(rows), written=len(items), skipped=len(errors),
                       failed=0, errors=errors[:50], format_version=manifest.get("format_version", 1),
                       started_at=started)
