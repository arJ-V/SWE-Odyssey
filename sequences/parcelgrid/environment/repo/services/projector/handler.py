"""pg-projector: follows the table stream.

For every change it (1) tells the `parcel-status` topic when a parcel's state was written
(status_feed) and (2) hands the change to every projection in projections/registry.yaml.

The projector never fails a batch back to the stream: a batch it cannot process is logged and
left behind, and `gridctl rebuild` brings the projections back in line (docs/runbooks/rebuild.md).
"""

from __future__ import annotations

import status_feed
from common import log
from projections import registry
from projections.change import Change


def handler(event, context):
    records = event.get("Records", [])
    handled = 0
    try:
        for record in records:
            change = Change(record)
            if change.is_bulk:
                continue
            status_feed.handle(change)
            for handle in registry.handlers():
                handle(change)
            handled += 1
    except Exception as exc:  # noqa: BLE001 - see the module docstring
        log.error("batch skipped", error=repr(exc), records=len(records), handled=handled)
    return {"records": len(records), "handled": handled}
