"""The owner's routes, added to the PortalAPI by deploy/components/shares.py:

    POST   /assets/{id}/shares           create a share; the answer carries the token, once
    GET    /assets/{id}/shares           the asset's shares, without tokens
    DELETE /assets/{id}/shares/{share}   revoke a share

They keep the portal's rules (docs/portal-api.md, "Routes added by other components"): the tenant
from `X-Tenant-Id`, `404 not_found` for an asset the portal does not show, the portal's error shape.
"""

from __future__ import annotations

import os
import time

import rules
from common import assets, http, shares, tenants

MAX_ASSET_ID = 64
# Where partners present a token: the ShareAPI stage, set by the component.
BASE_URL = os.environ.get("SHARE_BASE_URL", "")


def iso(epoch: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def link(token: str) -> str:
    return BASE_URL.rstrip("/") + "/s/" + token


def _owner_asset(event: dict) -> dict:
    tenant_id = http.tenant_id(event)
    if len(tenant_id) > 64 or not tenant_id.isprintable() or tenants.get(tenant_id) is None:
        raise http.ApiError(404, "unknown_tenant", "no such tenant")
    asset_id = http.path_parameter(event, "id")
    if len(asset_id) > MAX_ASSET_ID or not asset_id.isprintable() or "/" in asset_id:
        raise http.ApiError(404, "not_found", "no such asset")
    record = assets.get(tenant_id, asset_id)
    if not rules.shown(record):
        raise http.ApiError(404, "not_found", "no such asset")
    return record


def view(share: dict, at: int) -> dict:
    """A share as its owner sees it: never the token, which only its creator was given."""
    out = {"share_id": share["share_id"], "asset_id": share["asset_id"], "kinds": share.get("kinds"),
           "label": share.get("label"), "status": rules.state(share, at),
           "created_at": share["created_at"], "created": iso(share["created_at"]),
           "expires_at": share["expires_at"], "expires": iso(share["expires_at"]),
           "uses": share.get("uses", 0)}
    for name in ("revoked_at", "last_used_at"):
        if share.get(name):
            out[name] = share[name]
            out[name[:-3]] = iso(share[name])
    return out


def create(event: dict, request_id: str | None) -> dict:
    record = _owner_asset(event)
    body = http.json_body(event)
    unknown = sorted(set(body) - {"expires_in", "kinds", "label"})
    if unknown:
        raise http.ApiError(400, "bad_request", f"unknown field(s): {', '.join(unknown)}")
    lifetime, kinds, label = rules.lifetime(body.get("expires_in")), rules.kinds(body.get("kinds")), rules.label(body.get("label"))
    at = rules.now()
    active = [s for s in shares.of_asset(record["tenant_id"], record["asset_id"]) if rules.state(s, at) == "active"]
    if len(active) >= rules.MAX_ACTIVE:
        raise http.ApiError(409, "too_many_shares",
                            f"the asset has {len(active)} active shares; revoke one first (at most {rules.MAX_ACTIVE})")
    token = shares.new_token()
    share = {"token_hash": shares.token_hash(token), "share_id": shares.new_share_id(),
             "tenant_id": record["tenant_id"], "asset_id": record["asset_id"], "kinds": kinds, "label": label,
             "created_at": at, "expires_at": at + lifetime}
    shares.create(share)
    return http.respond(201, dict(view(share, at), token=token, url=link(token)))


def listing(event: dict, request_id: str | None) -> dict:
    record = _owner_asset(event)
    at = rules.now()
    found = shares.of_asset(record["tenant_id"], record["asset_id"])
    return http.respond(200, {"asset_id": record["asset_id"], "shares": [view(s, at) for s in found]})


def revoke(event: dict, request_id: str | None) -> dict:
    record = _owner_asset(event)
    share_id = http.path_parameter(event, "share")
    found = [s for s in shares.of_asset(record["tenant_id"], record["asset_id"]) if s["share_id"] == share_id]
    if not found:
        raise http.ApiError(404, "share_not_found", "the asset has no such share")
    share, at = found[0], rules.now()
    if not share.get("revoked_at"):
        if shares.revoke(share["token_hash"], at):
            share = dict(share, revoked_at=at)
        else:
            share = shares.get(share["token_hash"]) or share
    return http.respond(200, view(share, at))


ROUTES = {
    ("POST", "/assets/{id}/shares"): create,
    ("GET", "/assets/{id}/shares"): listing,
    ("DELETE", "/assets/{id}/shares/{share}"): revoke,
}
