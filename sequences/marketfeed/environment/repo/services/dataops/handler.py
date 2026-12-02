"""mf-dataops: data operations that need write access to the catalogue tables.

    {"op": "seed"}      load the seed catalogue into an empty account (no-op once seeded)

Deploys and operators have no direct write access to products, prices or price_cache; they invoke
this function instead (tools/seed.py, deploy/components/store.py).
"""

from runtime import layers

layers.load()

import seed  # noqa: E402

OPERATIONS = {"seed": seed.run}


def handle(event, context):
    operation = OPERATIONS.get(event.get("op"))
    if operation is None:
        raise ValueError(f"unknown op {event.get('op')!r}; known: {sorted(OPERATIONS)}")
    return operation(event)
