"""Operator actions of mv-analyze, invoked directly with `{"action": ..., "tenant_id": ...}`
(docs/runbooks/analysis.md). Each answers `{"ok": true, ...}` or `{"ok": false, "error", "message"}`.

    analyze   tenant_id, asset_id, [analyses], [scene_threshold], [reference_lufs]
    show      tenant_id, asset_id
    forget    tenant_id, asset_id                 remove the stored analysis
    stats     tenant_id                           how many items, by the analyzer that made them
    prune     tenant_id, [after]                  remove items whose asset record is gone; a page per call

Every action names one tenant, and those that name an asset name one asset: there is no analysis of
a whole library and no listing across tenants. An operator analyses an asset when its owner asks
why the portal shows what it shows, not to fill the store.
"""

from __future__ import annotations

import analysis
from common import analysis_store, assets, tenants

PRUNE_PAGE = 100


class ActionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _tenant(event: dict) -> str:
    tenant_id = event.get("tenant_id")
    if not isinstance(tenant_id, str) or not tenant_id or len(tenant_id) > 64 or not tenant_id.isprintable():
        raise ActionError("bad_request", "tenant_id is required")
    if tenants.get(tenant_id) is None:
        raise ActionError("unknown_tenant", f"no tenant {tenant_id}")
    return tenant_id


def _record(event: dict) -> dict:
    tenant_id = _tenant(event)
    asset_id = event.get("asset_id")
    if not isinstance(asset_id, str) or not asset_id or "/" in asset_id or len(asset_id) > 64:
        raise ActionError("bad_request", "asset_id is required")
    record = assets.get(tenant_id, asset_id)
    if record is None:
        raise ActionError("not_found", f"{tenant_id} has no asset {asset_id}")
    return record


def analyze(event: dict) -> dict:
    record = _record(event)
    try:
        names = analysis.wanted(record, event.get("analyses"))
        item = analysis.run(record, names, analysis.settings(event))
    except analysis.Refused as exc:
        raise ActionError(exc.code, exc.message) from exc
    return {"ok": True, "state": record["state"], "analysis": analysis.view(item, record)}


def show(event: dict) -> dict:
    record = _record(event)
    item = analysis_store.get(record["tenant_id"], record["asset_id"])
    if item is None:
        raise ActionError("not_analyzed", f"{record['asset_id']} has not been analysed")
    return {"ok": True, "state": record["state"], "analysis": analysis.view(item, record)}


def forget(event: dict) -> dict:
    record = _record(event)
    return {"ok": True, "removed": analysis_store.forget(record["tenant_id"], record["asset_id"])}


def stats(event: dict) -> dict:
    tenant_id = _tenant(event)
    items, by_analyzer = 0, {}
    for item in analysis_store.iter_items(tenant_id, attributes=("analyzer",)):
        items += 1
        key = str(item.get("analyzer"))
        by_analyzer[key] = by_analyzer.get(key, 0) + 1
    return {"ok": True, "tenant_id": tenant_id, "items": items, "by_analyzer": by_analyzer,
            "older_analyzer": items - by_analyzer.get(str(analysis.ANALYZER), 0)}


def prune(event: dict) -> dict:
    """One page of the tenant's items; those whose asset has no record any more are removed. A deleted
    asset keeps its analysis: it may be restored."""
    tenant_id = _tenant(event)
    after = event.get("after")
    if after is not None and (not isinstance(after, str) or not after):
        raise ActionError("bad_request", "after: the `next` of the previous call")
    items, following = analysis_store.page(tenant_id, after=after, limit=PRUNE_PAGE, attributes=("asset_id",))
    removed = []
    for item in items:
        if assets.get(tenant_id, item["asset_id"]) is None and analysis_store.forget(tenant_id, item["asset_id"]):
            removed.append(item["asset_id"])
    return {"ok": True, "tenant_id": tenant_id, "checked": len(items), "removed": removed, "next": following}


ACTIONS = {"analyze": analyze, "show": show, "forget": forget, "stats": stats, "prune": prune}


def run(event: dict) -> dict:
    action = ACTIONS.get(event.get("action"))
    if action is None:
        return {"ok": False, "error": "unknown_action", "message": f"actions: {', '.join(sorted(ACTIONS))}"}
    try:
        return action(event)
    except ActionError as exc:
        return {"ok": False, "error": exc.code, "message": exc.message}
