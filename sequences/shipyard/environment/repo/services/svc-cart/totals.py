"""Cart arithmetic, in integer minor units."""


def price(items: int, unit: int, *, currency: str, free_from: int, shipping: int) -> dict:
    subtotal = items * unit
    shipping_due = 0 if subtotal >= free_from else shipping
    return {"currency": currency, "items": items, "subtotal": subtotal, "shipping": shipping_due,
            "total": subtotal + shipping_due}
