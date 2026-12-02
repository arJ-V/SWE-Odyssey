"""The seed catalogue: 80 products, 240 price rows, three regions.

The data is generated, not stored, and is the same on every run. It mirrors how the catalogue
grew: a base price for every product entered through the API when it was listed, regional prices
loaded by bulk import, later corrections through the API, and a handful of products that never got
a price row and are still served from their list price. Seeded price rows carry the pricing
desk's sign-off notes, as rows entered through the desk's tooling do.
"""

SKU_COUNT = 80
PRICE_ROWS = 240
CATEGORIES = ("audio", "kitchen", "garden", "office", "outdoor", "toys", "lighting", "storage")
ADJECTIVES = ("Compact", "Classic", "Foldable", "Heavy-duty", "Cordless", "Stackable", "Slim", "Weatherproof")
NOUNS = ("speaker", "kettle", "trowel", "organiser", "lantern", "puzzle", "floor lamp", "crate")

LISTED = 1_717_200_000          # 2024-06-01T00:00:00Z: when the catalogue went live
OPENING = 946_684_800           # 2000-01-01T00:00:00Z: opening prices carried over from the old system
US_CORRECTION = 1_748_736_000   # 2025-06-01T00:00:00Z: the US desk's corrections, entered through the API
DESK = "pricing-desk@marketfeed.example"


def sku(index: int) -> str:
    return f"SKU-{index:05d}"


def has_price_rows(index: int) -> bool:
    return index % 20 != 5


def base_amount(index: int) -> int:
    return 500 + (index * 37) % 9500


def products(stamp: str) -> list[dict]:
    items = []
    for index in range(1, SKU_COUNT + 1):
        kind = index % len(CATEGORIES)
        name = f"{ADJECTIVES[(index // 8) % len(ADJECTIVES)]} {NOUNS[kind]} {index:05d}"
        items.append({
            "sku": sku(index),
            "name": name,
            "category": CATEGORIES[kind],
            "description": (f"{name}. Part of the {CATEGORIES[kind]} range, sold in all regions. " * 250).strip(),
            "list_price": base_amount(index) + 100,
            "supplier": f"supplier-{index % 23:02d}",
            "created_at": stamp,
        })
    return items


def _sign_off(index: int, scope: str, note: str) -> str:
    line = (f"{note} for {sku(index)} in {scope}: reviewed against the margin floor and the competitor basket, "
            f"approved by the desk lead and countersigned by finance (request PR-{10_000 + index}). ")
    return (line * 32).strip()


def _api_row(index: int, scope: str, effective_at: int, amount: int, note: str) -> dict:
    return {"sku": sku(index), "sk": f"{scope}#{effective_at}", "region": scope, "amount": amount,
            "effective_at": effective_at, "source": "api", "changed_by": DESK, "note": note,
            "sign_off": _sign_off(index, scope, note), "updated_at": "2025-06-01T00:00:00Z"}


def _import_row(index: int, scope: str, effective_at: str, amount: int, import_id: str) -> dict:
    return {"sku": sku(index), "sk": f"{scope}#{effective_at}", "region": scope, "amount": amount,
            "effective_at": effective_at, "source": "import", "import_id": import_id, "changed_by": DESK,
            "note": f"bulk import {import_id}", "sign_off": _sign_off(index, scope, f"bulk import {import_id}"),
            "updated_at": effective_at}


def price_rows() -> list[dict]:
    rows = []
    for index in range(1, SKU_COUNT + 1):
        if not has_price_rows(index):
            continue
        amount = base_amount(index)
        rows.append(_api_row(index, "*", LISTED + index * 60, amount, "base price at listing"))
        if index % 7 == 0:
            rows.append(_api_row(index, "*", OPENING + index, amount + 300, "opening price carried over"))
        if index % 2 == 0:
            rows.append(_import_row(index, "eu", "2024-09-01T00:00:00Z", amount + 180, "eu-autumn-2024"))
            rows.append(_import_row(index, "eu", "2025-01-15T00:00:00Z", amount + 150, "eu-winter-2025"))
        if index % 4 == 0:
            rows.append(_import_row(index, "jp", "2025-02-01T00:00:00Z", amount * 2, "jp-launch-2025"))
        if index % 5 == 0:
            rows.append(_import_row(index, "us", "2025-03-01T00:00:00Z", amount + 80, "us-spring-2025"))
            rows.append(_api_row(index, "us", US_CORRECTION + index, amount + 40, "US desk correction"))
    # Earlier base prices, for as many products as it takes to reach the catalogue's row count.
    candidates = [index for step in (0, 1, 2) for index in range(1, SKU_COUNT + 1) if index % 3 == step and has_price_rows(index)]
    for index in candidates[:PRICE_ROWS - len(rows)]:
        rows.append(_api_row(index, "*", LISTED - 31_536_000 + index, base_amount(index) + 220, "previous base price"))
    return rows
