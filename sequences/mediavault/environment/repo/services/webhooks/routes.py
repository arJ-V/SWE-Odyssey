"""The tenant's routes, added to the PortalAPI by deploy/components/webhooks.py and listed, with their
answers, in docs/runbooks/webhooks.md.

They keep the portal's rules (docs/portal-api.md, "Routes added by other components"): the tenant
from `X-Tenant-Id`, `404 unknown_tenant` for a tenant that does not exist, the portal's error shape.
An endpoint of another tenant is `404 endpoint_not_found`, like one that never existed.
"""

from __future__ import annotations

import base64
import binascii
import re

import deliver
import endpoints
import events
from common import http, tenants, webhook_store

DEFAULT_PAGE = 50
MAX_PAGE = 200


def _tenant(event: dict) -> str:
    tenant_id = http.tenant_id(event)
    if len(tenant_id) > 64 or not tenant_id.isprintable() or tenants.get(tenant_id) is None:
        raise http.ApiError(404, "unknown_tenant", "no such tenant")
    return tenant_id


def _endpoint(event: dict) -> tuple[str, dict]:
    tenant_id = _tenant(event)
    endpoint_id = http.path_parameter(event, "id")
    found = webhook_store.endpoint(tenant_id, endpoint_id) if endpoint_id.isprintable() and len(endpoint_id) <= 64 else None
    if found is None:
        raise http.ApiError(404, "endpoint_not_found", "no such endpoint")
    return tenant_id, found


def _query(event: dict) -> dict:
    return event.get("queryStringParameters") or {}


def _limit(event: dict) -> int:
    raw = _query(event).get("limit")
    if raw is None:
        return DEFAULT_PAGE
    if not str(raw).isdigit() or not 1 <= int(raw) <= MAX_PAGE:
        raise http.ApiError(400, "bad_request", f"limit: a whole number from 1 to {MAX_PAGE}")
    return int(raw)


def encode_cursor(after: str | None) -> str | None:
    return base64.urlsafe_b64encode(after.encode()).decode().rstrip("=") if after else None


def _cursor(event: dict) -> str | None:
    raw = _query(event).get("cursor")
    if not raw:
        return None
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,400}", raw):
        raise http.ApiError(400, "bad_cursor", "cursor: pass back the `next` of the previous page")
    try:
        return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode()
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise http.ApiError(400, "bad_cursor", "cursor: pass back the `next` of the previous page") from exc


def _only(body: dict, allowed: tuple[str, ...]) -> None:
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise http.ApiError(400, "bad_request", f"unknown field(s): {', '.join(unknown)}")


def create(event: dict) -> dict:
    tenant_id = _tenant(event)
    body = http.json_body(event)
    _only(body, endpoints.FIELDS)
    url = endpoints.url(body.get("url"))
    kinds = endpoints.event_types(body.get("events"))
    text = endpoints.description(body.get("description"))
    if len(webhook_store.endpoints(tenant_id)) >= endpoints.MAX_ENDPOINTS:
        raise http.ApiError(409, "too_many_endpoints",
                            f"a tenant has at most {endpoints.MAX_ENDPOINTS} endpoints; delete one first")
    stored, secret = webhook_store.create_endpoint(tenant_id, url=url, events=kinds, description=text)
    return http.respond(201, dict(endpoints.view(stored, webhook_store.now()), secret=secret))


def listing(event: dict) -> dict:
    tenant_id = _tenant(event)
    at = webhook_store.now()
    return http.respond(200, {"endpoints": [endpoints.view(e, at) for e in webhook_store.endpoints(tenant_id)]})


def show(event: dict) -> dict:
    _, found = _endpoint(event)
    return http.respond(200, endpoints.view(found, webhook_store.now()))


def change(event: dict) -> dict:
    tenant_id, found = _endpoint(event)
    body = http.json_body(event)
    _only(body, (*endpoints.FIELDS, "enabled"))
    changes, remove = {}, ()
    if "url" in body:
        changes["url"] = endpoints.url(body["url"])
    if "events" in body:
        changes["events"] = endpoints.event_types(body["events"])
    if "description" in body:
        changes["description"] = endpoints.description(body["description"])
    if "enabled" in body:
        if not isinstance(body["enabled"], bool):
            raise http.ApiError(400, "bad_request", "enabled: true or false")
        if body["enabled"]:
            changes.update(status=webhook_store.ENABLED, consecutive_failures=0)
            remove = ("disabled_reason", "failing_since")
        else:
            changes.update(status=webhook_store.DISABLED, disabled_reason="disabled by the tenant")
    if not changes:
        raise http.ApiError(400, "bad_request", "nothing to change")
    try:
        stored = webhook_store.change_endpoint(tenant_id, found["endpoint_id"], changes, remove)
    except webhook_store.Missing as exc:
        raise http.ApiError(404, "endpoint_not_found", "no such endpoint") from exc
    return http.respond(200, endpoints.view(stored, webhook_store.now()))


def remove(event: dict) -> dict:
    tenant_id, found = _endpoint(event)
    webhook_store.delete_endpoint(tenant_id, found["endpoint_id"])
    return http.respond(200, {"endpoint_id": found["endpoint_id"], "deleted": True})


def rotate(event: dict) -> dict:
    _, found = _endpoint(event)
    try:
        stored, secret = webhook_store.rotate_secret(found)
    except webhook_store.Missing as exc:
        raise http.ApiError(409, "changed", "the endpoint changed meanwhile; try again") from exc
    return http.respond(200, dict(endpoints.view(stored, webhook_store.now()), secret=secret))


def test(event: dict) -> dict:
    tenant_id, found = _endpoint(event)
    sample = events.test_event(tenant_id, found["endpoint_id"])
    outcome = deliver.attempt_once(found, sample, 1)
    webhook_store.record_attempt(tenant_id, dict(endpoint_id=found["endpoint_id"], event_id=sample["event_id"],
                                                 type=sample["type"], attempt=1, test=True, **outcome.record()))
    return http.respond(200, dict(outcome.record(), delivered=outcome.delivered, event_id=sample["event_id"]))


def attempt_view(item: dict) -> dict:
    names = ("event_id", "type", "attempt", "outcome", "http_status", "error", "duration_ms", "response", "at",
             "final", "test")
    return {name: item[name] for name in names if name in item}


def deliveries(event: dict) -> dict:
    tenant_id, found = _endpoint(event)
    items, after = webhook_store.attempts(tenant_id, found["endpoint_id"], limit=_limit(event), after=_cursor(event))
    return http.respond(200, {"endpoint_id": found["endpoint_id"], "deliveries": [attempt_view(i) for i in items],
                              "next": encode_cursor(after)})


def event_view(item: dict) -> dict:
    return {"event_id": item["event_id"], "type": item["type"], "asset_id": item.get("asset_id"),
            "created_at": item.get("created_at"), "endpoints": item.get("queued_to") or [],
            "queued": bool(item.get("fanned_out"))}


def event_listing(event: dict) -> dict:
    tenant_id = _tenant(event)
    asset_id = _query(event).get("asset_id")
    if asset_id:
        if len(asset_id) > 64 or not asset_id.isprintable() or "#" in asset_id:
            raise http.ApiError(400, "bad_request", "asset_id: an asset id")
        found = []
        for mark in webhook_store.history(tenant_id, asset_id):
            stored = webhook_store.event(tenant_id, mark["event_id"])
            found.append(event_view(stored) if stored else
                         {"event_id": mark["event_id"], "type": mark["type"], "asset_id": asset_id,
                          "created_at": mark.get("at"), "expired": True})
        return http.respond(200, {"asset_id": asset_id, "events": found})
    items, after = webhook_store.events(tenant_id, limit=_limit(event), after=_cursor(event))
    return http.respond(200, {"events": [event_view(i) for i in items], "next": encode_cursor(after)})


ROUTES = {
    ("POST", "/webhooks"): create,
    ("GET", "/webhooks"): listing,
    ("GET", "/webhooks/events"): event_listing,
    ("GET", "/webhooks/{id}"): show,
    ("PATCH", "/webhooks/{id}"): change,
    ("DELETE", "/webhooks/{id}"): remove,
    ("POST", "/webhooks/{id}/secret"): rotate,
    ("POST", "/webhooks/{id}/test"): test,
    ("GET", "/webhooks/{id}/deliveries"): deliveries,
}
