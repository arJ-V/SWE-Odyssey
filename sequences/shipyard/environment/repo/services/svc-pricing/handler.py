"""svc-pricing: the shelf price of a product.

    GET /pricing?sku=KETTLE-2L[&promo=CODE]   -> list price, markup and the price charged
"""

from common import service

import catalog


def work(params, cfg):
    sku = params["sku"]
    cost = catalog.cost(cfg["price_list"], sku)
    price = catalog.shelf_price(cost, int(cfg["markup_percent"]), cfg["rounding"])
    promo = params.get("promo")
    if promo and promo == cfg["promo_code"]:
        price = catalog.shelf_price(cost, max(int(cfg["markup_percent"]) - 10, 0), cfg["rounding"])
    return {"sku": sku, "price_list": cfg["price_list"], "cost": cost, "price": price, "promo_applied": bool(
        promo and promo == cfg["promo_code"])}


def probe(cfg):
    return [] if cfg["price_list"] in catalog.LISTS else [f"unknown price list {cfg['price_list']}"]


handler = service.entrypoint(work, probe=probe)
