"""zone_orders_today@1 (view zone_demand), read by the ops board. Meaning: docs/features/catalog.md.

Counters: one input, `count`, per delivery zone and UTC day.
"""

from featurely.stream import api

SOURCES = ("orders",)


def handle(event: dict) -> list:
    if event.get("type") != "order_placed" or api.is_test(event["customer_id"]):
        return []
    return [api.increment(event["zone_id"], api.utc_day(event["time_ms"]), "count", 1)]
