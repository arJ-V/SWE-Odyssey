"""Operator actions of mv-edge (docs/runbooks/edge-cache.md). Invoked directly; each answers
{"ok": true, ...} or {"ok": false, "error", "message"}.

    {"action": "purge", "tenant_id": "...", "asset_id": "...", "reason": "..."}   one asset
    {"action": "purge", "tenant_id": "...", "reason": "..."}                      one tenant
    {"action": "purge", "kind": "...", "reason": "..."}                           one kind, every tenant
    {"action": "purge", "everything": true, "reason": "..."}                      the whole store
    {"action": "inspect", "tenant_id": "...", "asset_id": "..."}                  what is kept for an asset
    {"action": "stats", "tenant_id": "..."}                                       a tenant's entries, by kind

A purge needs a `reason`; it is kept on the fence it leaves. `inspect` shows an entry's status,
age, freshness and the fences over it, not the answer itself (its links are live credentials for
a tenant's files).

A kind purge does not ask whether the kind is in service: a kind taken out of service is exactly
the one whose entries need purging, and the registry no longer lists it by then.
"""

from __future__ import annotations

import re
from collections import Counter

import serve
from common import edge_cache


class OperatorError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code, self.message = code, message or code


def _reason(event: dict) -> str:
    reason = event.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise OperatorError("reason_required", "say why in `reason`; it is kept with the purge")
    return reason.strip()


def _tenant(event: dict, required: bool = True) -> str | None:
    tenant_id = event.get("tenant_id")
    if tenant_id is None and not required:
        return None
    if not isinstance(tenant_id, str) or not re.match(r"^t-[a-z0-9-]{1,40}$", tenant_id):
        raise OperatorError("bad_request", "tenant_id is a tenant id")
    return tenant_id


def purge(event: dict) -> dict:
    reason = _reason(event)
    tenant_id = _tenant(event, required=False)
    asset_id, kind = event.get("asset_id"), event.get("kind")
    scopes = sum(bool(x) for x in (tenant_id, kind, event.get("everything")))
    if scopes != 1:
        raise OperatorError("bad_request", "purge one of: tenant_id (with or without asset_id), kind, everything")
    if kind is not None:
        if not isinstance(kind, str) or not serve.KIND.match(kind):
            raise OperatorError("bad_request", "kind is a kind's name")
        return {"scope": f"kind {kind}", "deleted": edge_cache.purge_kind(kind, reason)}
    if event.get("everything"):
        return {"scope": "everything", "deleted": edge_cache.purge_everything(reason)}
    if asset_id is not None:
        if not isinstance(asset_id, str) or not serve.ASSET_ID.match(asset_id):
            raise OperatorError("bad_request", "asset_id is an asset id")
        return {"scope": f"asset {tenant_id}/{asset_id}", "deleted": edge_cache.purge_asset(tenant_id, asset_id, reason)}
    return {"scope": f"tenant {tenant_id}", "deleted": edge_cache.purge_tenant(tenant_id, reason)}


def inspect(event: dict) -> dict:
    tenant_id = _tenant(event)
    asset_id = event.get("asset_id")
    if not isinstance(asset_id, str) or not serve.ASSET_ID.match(asset_id):
        raise OperatorError("bad_request", "asset_id is an asset id")
    now = edge_cache.now_ms()
    shown = []
    for entry in edge_cache.entries_of(tenant_id, asset_id):
        shown.append({"kind": entry["kind"], "status": int(entry["status"]),
                      "age_sec": max(0, (now - int(entry["stored_ms"])) // 1000),
                      "fresh_for_sec": max(0, (int(entry["fresh_until_ms"]) - now) // 1000),
                      "origin_ms": int(entry.get("origin_ms") or 0)})
    fences = {name: max(0, (now - purged) // 1000) for name, purged in edge_cache.fences_of(tenant_id, asset_id).items()}
    return {"tenant_id": tenant_id, "asset_id": asset_id, "entries": sorted(shown, key=lambda e: e["kind"]),
            "fences_sec_ago": fences}


def stats(event: dict) -> dict:
    tenant_id = _tenant(event)
    now = edge_cache.now_ms()
    entries = edge_cache.entries_of(tenant_id)
    fresh = [e for e in entries if int(e.get("fresh_until_ms") or 0) > now]
    return {"tenant_id": tenant_id, "entries": len(entries), "fresh": len(fresh),
            "by_kind": dict(sorted(Counter(e["kind"] for e in fresh).items())),
            "by_status": {str(k): v for k, v in sorted(Counter(int(e["status"]) for e in fresh).items())},
            "assets": len({e["asset_id"] for e in fresh})}


ACTIONS = {"purge": purge, "inspect": inspect, "stats": stats}


def run(event: dict) -> dict:
    action = ACTIONS.get(event.get("action"))
    if action is None:
        return {"ok": False, "error": "unknown_action", "message": f"actions: {', '.join(sorted(ACTIONS))}"}
    try:
        return dict(action(event), ok=True)
    except OperatorError as exc:
        return {"ok": False, "error": exc.code, "message": exc.message}
    except Exception as exc:  # noqa: BLE001 - operators get the reason, not a stack trace
        return {"ok": False, "error": type(exc).__name__, "message": str(exc)}
