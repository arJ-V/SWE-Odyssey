"""Cost prices by price list, and the shelf-price rule. Amounts are integer minor units."""

LISTS = {
    "retail-2026": {"KETTLE-2L": 1890, "TOASTER-4S": 2450, "MUG-SET-6": 990, "LAMP-DESK": 3120, "SCALE-KITCHEN": 1340},
    "trade-2026": {"KETTLE-2L": 1520, "TOASTER-4S": 1980, "MUG-SET-6": 760, "LAMP-DESK": 2590, "SCALE-KITCHEN": 1090},
}


def cost(price_list: str, sku: str) -> int:
    return LISTS[price_list][sku]


def shelf_price(cost_price: int, markup_percent: int, rounding: str) -> int:
    raw = cost_price * (100 + markup_percent)
    if rounding == "up-to-9":            # 1234 -> 1239
        return (raw // 100) // 10 * 10 + 9
    if rounding == "nearest-10":
        return ((raw + 500) // 1000) * 10
    return (raw + 50) // 100             # "exact": nearest minor unit
