"""What mv-webhooks announces, and the body every delivery carries.

Types (`TYPES`; when each is announced: decide.py and docs/adr/0019-webhooks.md): `asset.ready`
(once per asset), `asset.failed`, `asset.deleted`, `asset.restored`; and `webhook.test`, sent by
`POST /webhooks/{id}/test` only, never queued or kept.

The body is compact JSON with sorted keys, the same text for every endpoint and attempt:
`{"created_at", "data": {"asset": {...}}, "id", "tenant_id", "type", "version"}`. `data.asset` is
the asset as the APIs show it (`views.summary()`: `views.PUBLIC` and the kinds whose files the record
names, from the registry). A removed record leaves its ids, `"state": "deleted"` and `"removed": true`.
"""

from __future__ import annotations

import json

from common import assets, views, webhook_store

READY, FAILED, DELETED, RESTORED = "asset.ready", "asset.failed", "asset.deleted", "asset.restored"
TYPES = (READY, FAILED, DELETED, RESTORED)
TEST = "webhook.test"
FORMAT_VERSION = 1

# The asset states the types are about. They are names from common/assets.py: a renamed state
# stops this module from loading rather than silently never announcing.
USABLE = ("ready", "partial")
REFUSED = "failed"
GONE = "deleted"
for _state in (*USABLE, REFUSED, GONE):
    if _state not in assets.STATES:
        raise ImportError(f"asset state {_state!r} is not in common/assets.py STATES")


def text(payload: dict) -> str:
    """The body's text: compact, keys in a fixed order, so every attempt is byte for byte the same."""
    return json.dumps(payload, separators=(",", ":"), sort_keys=True)


def asset_view(record: dict) -> dict:
    return views.summary(record)


def build(kind: str, tenant_id: str, record: dict | None, *, asset_id: str, at_ms: int | None = None) -> dict:
    """A new event of `kind` about an asset; `record` None means the record is gone."""
    at_ms = at_ms if at_ms is not None else webhook_store.now_ms()
    event_id = webhook_store.new_event_id(at_ms)
    if record is None:
        data = {"asset": {"asset_id": asset_id, "tenant_id": tenant_id, "state": GONE}, "removed": True}
    else:
        data = {"asset": asset_view(record)}
    payload = {"id": event_id, "type": kind, "created_at": at_ms // 1000, "tenant_id": tenant_id, "data": data,
               "version": FORMAT_VERSION}
    return {"event_id": event_id, "type": kind, "asset_id": asset_id, "created_at": at_ms // 1000,
            "payload": text(payload)}


def test_event(tenant_id: str, endpoint_id: str) -> dict:
    at_ms = webhook_store.now_ms()
    event_id = webhook_store.new_event_id(at_ms)
    payload = {"id": event_id, "type": TEST, "created_at": at_ms // 1000, "tenant_id": tenant_id,
               "data": {"endpoint_id": endpoint_id}, "version": FORMAT_VERSION}
    return {"event_id": event_id, "type": TEST, "created_at": at_ms // 1000, "payload": text(payload)}


def wanted_by(endpoint: dict, kind: str) -> bool:
    return kind in (endpoint.get("events") or ())
