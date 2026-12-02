"""mf-projector: keeps price_cache in step with the prices table.

Invoked by the prices stream with change records, and directly with {"op": "rebuild"} by
`feedctl cache rebuild`. It is the only writer of the cache (docs/adr/0005-derived-cache.md).
"""

from runtime import layers

layers.load()

import rebuild  # noqa: E402
import stream  # noqa: E402


def handle(event, context):
    if "Records" in event:
        return stream.process(event["Records"])
    if event.get("op") == "rebuild":
        return rebuild.run(event)
    raise ValueError(f"mf-projector does not understand this event: {sorted(event)[:5]}")
