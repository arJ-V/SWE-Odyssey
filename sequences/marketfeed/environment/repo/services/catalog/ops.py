"""The operations of the pricing API. Each takes a Request and returns (status, body)."""

from common import cache, clients, clock, config, keys, money, validation


def put_price(request):
    """PUT /prices/{sku}: record a price for a region (or "*") as of effective_at."""
    sku = validation.sku(request.path.get("sku"))
    scope = validation.scope(request.body["region"])
    try:
        amount = money.to_minor(request.body["price"])
    except ValueError:
        raise validation.Invalid("bad_price", repr(request.body["price"])) from None
    now = clock.now_seconds()
    effective_at = int(request.body.get("effective_at", now))
    if effective_at > now:
        raise validation.Invalid("effective_at_in_future", str(effective_at))
    clients.table(config.PRICES).put_item(Item={
        "sku": sku,
        "sk": keys.price_sk(scope, effective_at),
        "region": scope,
        "amount": amount,
        "effective_at": effective_at,
        "source": "api",
        "updated_at": clock.iso(now),
    })
    return 200, {"sku": sku, "region": scope, "amount": amount, "effective_at": effective_at}


def get_price(request):
    """GET /prices/{sku}?region=: the current price, from the cache."""
    sku = validation.sku(request.path.get("sku"))
    region = validation.region(request.query.get("region"))
    item = cache.get(sku, region)
    if item is None:
        return 404, {"error": "no_price", "sku": sku, "region": region}
    effective_at = item["effective_at"]
    return 200, {
        "sku": sku,
        "region": region,
        "current": int(item["amount"]),
        "effective_at": effective_at if isinstance(effective_at, str) else int(effective_at),
    }


def get_legacy_price(request):
    """GET /legacy/price/{sku}: the product's list price, as the old storefront reads it."""
    sku = validation.sku(request.path.get("sku"))
    product = clients.table(config.PRODUCTS).get_item(Key={"sku": sku}).get("Item")
    if product is None or "list_price" not in product:
        return 404, {"error": "no_list_price", "sku": sku}
    return 200, {"sku": sku, "list_price": int(product["list_price"]), "currency": "USD"}
