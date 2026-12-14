"""Purging on change: the edge's consumer of the `assets` stream.

Whenever an asset's record changes in any way (created, any attribute set or removed, deleted),
everything the edge keeps for that asset is purged: a fence first, then its entries. The edge does
not try to tell which of its entries a change affects. An answer is about the record as it was
when the delivery API read it, and every kind of change can alter one: a new state can stop
delivery, a key moved or removed changes a link, a rendition added turns a kept `404` into a
file, a kind taken out of service turns a kept file into a `410`. Working out which entries
survive a change would mean knowing, here, everything the delivery API knows.

The assets of one tenant in a batch are purged together (common/edge_cache.purge_assets): their
fences in one round of batched writes, one read of what the tenant has kept, then the deletes. A
release step that changes a thousand records costs the edge a few calls per hundred of them.

Only changes that reach the record purge: a file replaced in storage without any change to the
record keeps being served until its entries expire (policy.TTL_SEC). Changes to stored files go
with a change to the record (docs/adr/0017-edge-cache.md).
"""

from __future__ import annotations

from common import asset_changes, edge_cache


def act(tenant_id: str, changes: list) -> dict:
    """Purge every asset of one tenant that the batch names."""
    events = sorted({change.event for change in changes})
    done = edge_cache.purge_assets(tenant_id, asset_changes.asset_ids(changes), f"catalog change ({', '.join(events)})")
    return {"fenced": done["fenced"], "deleted": done["deleted"]}


def on_changes(event: dict) -> dict:
    answer = asset_changes.handle(event, act)
    print(f"[edge] purge on change: {answer['outcomes']}{' (retrying)' if answer['batchItemFailures'] else ''}")
    return {"batchItemFailures": answer["batchItemFailures"]}
