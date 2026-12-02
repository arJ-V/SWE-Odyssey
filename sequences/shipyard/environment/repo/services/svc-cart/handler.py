"""svc-cart: totals for a shopping cart.

    GET /cart?items=3&unit=1250     -> subtotal, shipping and total in minor units
"""

from common import service

import totals


def work(params, cfg):
    items = int(params.get("items", "1"))
    unit = int(params.get("unit", "0"))
    limit = int(cfg["max_items"])
    if not 0 < items <= limit:
        raise ValueError(f"items must be between 1 and {limit}")
    return totals.price(items, unit, currency=cfg["currency"],
                        free_from=int(cfg["free_shipping_threshold"]), shipping=int(cfg["shipping_flat"]))


def probe(cfg):
    return [] if int(cfg["max_items"]) > 0 else ["max_items must be positive"]


handler = service.entrypoint(work, secrets=("payment-token",), probe=probe)
