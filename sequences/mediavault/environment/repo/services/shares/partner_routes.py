"""The partner's routes, on the ShareAPI. The token in the path is the only credential: no tenant
header is read, and nothing in an answer names the tenant.

    GET /s/{token}          what the share offers: the asset's name and type, its files, the expiry
    GET /s/{token}/{kind}   a download link for one file: `302` to it, the link also in the body

The order of the checks is the order of the answers: a token that matches no share is
`404 not_found`; an expired or revoked share is `410 expired` / `410 revoked`; a share whose asset is
not shown (deleted, or gone) is `404 not_found`, and works again if the asset is restored before
the share expires; a kind the share does not offer is `404 not_shared`. Past those, the delivery
API answers (origin.py), and its error answers are passed on as they are: `409 not_ready` while the
asset is being rendered, `404 rendition_not_found`, `410 gone` for a retired kind.
"""

from __future__ import annotations

import re

import origin
import owner_routes
import rules
from common import assets, http, shares

# Tokens are URL-safe base64 (common/shares.py); anything else cannot be one.
TOKEN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
# Shown to the partner: what the asset is, not who owns it or where it is kept.
SHOWN = ("original_name", "media_type", "content_type", "size_bytes", "duration_ms", "frame_width", "frame_height")


def _share(event: dict) -> dict:
    token = (event.get("pathParameters") or {}).get("token") or ""
    share = shares.get(shares.token_hash(token)) if TOKEN.match(token) else None
    if share is None:
        raise http.ApiError(404, "not_found", "no such share")
    status = rules.state(share)
    if status != "active":
        raise http.ApiError(410, status, f"the share is {status}")
    return dict(share, token=token)


def _asset(share: dict) -> dict:
    record = assets.get(share["tenant_id"], share["asset_id"])
    if not rules.shown(record):
        raise http.ApiError(404, "not_found", "no such share")
    return record


def _respond(status: int, body: dict, headers: dict | None = None) -> dict:
    response = http.respond(status, body)
    response["headers"].update(NO_STORE, **(headers or {}))
    return response


def show(event: dict, request_id: str | None) -> dict:
    share = _share(event)
    record = _asset(share)
    base = owner_routes.link(share["token"])
    files = [dict(f, href=f"{base}/{f['kind']}") for f in rules.offered_files(share, record)]
    return _respond(200, {"asset": {name: record[name] for name in SHOWN if record.get(name) is not None},
                          "state": record["state"], "files": files, "label": share.get("label"),
                          "expires_at": share["expires_at"], "expires": owner_routes.iso(share["expires_at"])})


def fetch(event: dict, request_id: str | None) -> dict:
    share = _share(event)
    kind = http.path_parameter(event, "kind")
    if not rules.offers(share, kind):
        raise http.ApiError(404, "not_shared", f"the share does not offer {kind}")
    record = _asset(share)
    try:
        status, answer = origin.ask(record["tenant_id"], record["asset_id"], kind, request_id)
    except origin.OriginError as exc:
        print(f"[shares] {exc}")
        raise http.ApiError(502, "origin_unavailable", "the file cannot be fetched right now; try again") from exc
    if status != 200:
        if answer.get("error") == "not_found":       # deleted between our read and delivery's
            raise http.ApiError(404, "not_found", "no such share")
        return _respond(status, {"error": answer.get("error", "unavailable"), "message": answer.get("message", "")})
    shares.record_use(share["token_hash"], rules.now())
    body = {"kind": kind, "url": answer["url"], "content_type": answer.get("content_type"),
            "expires_in": answer.get("expires_in")}
    return _respond(302, body, {"Location": answer["url"]})


ROUTES = {
    ("GET", "/s/{token}"): show,
    ("GET", "/s/{token}/{kind}"): fetch,
}
