"""The tenant's routes, added to the PortalAPI by deploy/components/analyze.py:

    POST /assets/{id}/analysis    analyse the asset now; the answer is the analysis
    GET  /assets/{id}/analysis    the stored analysis

They keep the portal's rules (docs/portal-api.md, "Routes added by other components"): the tenant from
`X-Tenant-Id`, `404 not_found` for an asset the portal does not show (another tenant's, a deleted one,
an id that never existed), the portal's error shape. Whether an asset is shown is read from its record
on every request; the analysis store is never asked.
"""

from __future__ import annotations

import analysis
from common import analysis_store, assets, http, tenants

MAX_ASSET_ID = 64
# What the portal hides (services/portal/visibility.py holds the same rule for the portal itself).
HIDDEN = ("deleted",)
BODY = ("analyses", "scene_threshold", "reference_lufs")


def shown(record: dict | None) -> bool:
    return record is not None and record.get("state") not in HIDDEN


def owned_asset(event: dict) -> dict:
    tenant_id = http.tenant_id(event)
    if len(tenant_id) > 64 or not tenant_id.isprintable() or tenants.get(tenant_id) is None:
        raise http.ApiError(404, "unknown_tenant", "no such tenant")
    asset_id = http.path_parameter(event, "id")
    if len(asset_id) > MAX_ASSET_ID or not asset_id.isprintable() or "/" in asset_id:
        raise http.ApiError(404, "not_found", "no such asset")
    record = assets.get(tenant_id, asset_id)
    if not shown(record):
        raise http.ApiError(404, "not_found", "no such asset")
    return record


def _refused(exc: analysis.Refused) -> http.ApiError:
    return http.ApiError(exc.status, exc.code, exc.message)


def analyse(event: dict) -> dict:
    record = owned_asset(event)
    body = http.json_body(event)
    unknown = sorted(set(body) - set(BODY))
    if unknown:
        raise http.ApiError(400, "bad_request", f"unknown field(s): {', '.join(unknown)}")
    try:
        names = analysis.wanted(record, body.get("analyses"))
        item = analysis.run(record, names, analysis.settings(body))
    except analysis.Refused as exc:
        raise _refused(exc) from exc
    return http.respond(200, analysis.view(item, record))


def show(event: dict) -> dict:
    record = owned_asset(event)
    item = analysis_store.get(record["tenant_id"], record["asset_id"])
    if item is None:
        if not analysis.applicable(record.get("media_type")):
            raise http.ApiError(409, "not_applicable", f"nothing to analyse in {record.get('media_type') or 'this'} media")
        raise http.ApiError(404, "not_analyzed", "the asset has not been analysed; POST to analyse it")
    return http.respond(200, analysis.view(item, record))


ROUTES = {
    ("POST", "/assets/{id}/analysis"): analyse,
    ("GET", "/assets/{id}/analysis"): show,
}
