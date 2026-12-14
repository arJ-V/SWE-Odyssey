"""Bringing the index in line with the catalog.

`refresh_many()` is the one operation: it reads the named assets' records as they are now
(consistent reads) and makes the index agree with them. The stream of changes to `assets` only
says *which* assets changed; what the index should say is always taken from the records, never
from the changes. That makes the work order-free and repeatable: a change delivered twice, late,
or after a newer one gives the same index, and a batch retried after a failure redoes nothing
wrong.

A batch is handled as a batch. A release step can change every record of a tenant in a minute,
and the stream then delivers them a hundred at a time; one round of reads for the records
(catalog.py), one for their documents, and the index's writes for all of them sent together
(common/search_index.write) cost a few calls per hundred assets instead of a few per asset.

Outcomes, per asset:

| Outcome | When | What is written |
|---|---|---|
| `indexed` | the asset is shown and was not indexed, or its terms changed | its document |
| `updated` | the asset is shown, its terms are the same, something shown changed | its document |
| `unchanged` | the document already says what the record says | nothing |
| `removed` | the record is gone, or in a state search does not show | its document is deleted |
| `absent` | as `removed`, but the asset was not indexed | nothing |

A change to a record that search does not show (its rendition sizes, say) is `unchanged` and
costs the reads alone: a release step that rewrites every record's bookkeeping writes nothing
here.
"""

from __future__ import annotations

import catalog
import documents
from common import search_index


def plan(record: dict | None, previous: dict | None, registry: dict[str, dict] | None = None) -> tuple[str, dict | None]:
    """(outcome, change for search_index.write, or None when nothing is to be written)."""
    if not documents.indexable(record):
        if previous is None:
            return "absent", None
        return "removed", {"asset_id": previous["asset_id"], "doc": None}
    doc, found = documents.build(record, registry)
    change = {"asset_id": record["asset_id"], "doc": dict(doc, terms=found)}
    if documents.same_terms(previous, found):
        if not documents.differs(previous, doc):
            return "unchanged", None
        return "updated", change
    return "indexed", change


def refresh_many(tenant_id: str, asset_ids: list[str], registry: dict[str, dict] | None = None) -> dict:
    """Make the index agree with these assets' records. Returns {"outcomes": {outcome: count},
    "assets": {asset_id: outcome}, "truncated": [asset ids indexed under capped terms]}."""
    asset_ids = list(dict.fromkeys(asset_ids))
    records = catalog.records(tenant_id, asset_ids)
    held = search_index.documents(tenant_id, asset_ids)
    changes, per_asset, truncated = [], {}, []
    for asset_id in asset_ids:
        previous = held.get(asset_id)
        if previous is not None:
            previous = dict(previous, asset_id=asset_id)
        outcome, change = plan(records.get(asset_id), previous, registry)
        per_asset[asset_id] = outcome
        if change is not None:
            changes.append(change)
            if change.get("doc") and change["doc"].get("truncated"):
                truncated.append(asset_id)
    written = search_index.write(tenant_id, changes) if changes else {}
    outcomes: dict[str, int] = {}
    for outcome in per_asset.values():
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    return {"outcomes": outcomes, "assets": per_asset, "truncated": truncated, "written": written}


def refresh(tenant_id: str, asset_id: str, registry: dict[str, dict] | None = None) -> dict:
    """refresh_many() for one asset: {"asset_id", "outcome", "truncated", ...counts written}."""
    result = refresh_many(tenant_id, [asset_id], registry)
    return dict(result["written"], asset_id=asset_id, outcome=result["assets"][asset_id],
                truncated=asset_id in result["truncated"])
