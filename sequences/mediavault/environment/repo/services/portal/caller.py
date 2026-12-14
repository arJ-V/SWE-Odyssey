"""Who is calling, and which of their assets a request names.

PortalAPI is a tenant API like the upload and delivery APIs: every request names its tenant in
`X-Tenant-Id` (docs/api.md) and sees only that tenant's assets. A request for another tenant's asset
id answers `404 not_found`, the same as an id that does not exist; the portal never says that an id
belongs to someone else.
"""

from __future__ import annotations

from common import assets, http, tenants

import library
import visibility

# Tenant ids look like `t-<name>`; anything else is refused before a lookup.
MAX_TENANT_ID = 64
MAX_ASSET_ID = 64


def tenant(event: dict) -> dict:
    """The calling tenant's record; `401 tenant_required` without the header, `404 unknown_tenant`
    for a tenant that does not exist."""
    tenant_id = http.tenant_id(event)
    if len(tenant_id) > MAX_TENANT_ID or not tenant_id.isprintable():
        raise http.ApiError(404, "unknown_tenant", "no such tenant")
    record = tenants.get(tenant_id)
    if record is None:
        raise http.ApiError(404, "unknown_tenant", "no such tenant")
    return record


def asset_id(event: dict) -> str:
    value = http.path_parameter(event, "id")
    if len(value) > MAX_ASSET_ID or not value.isprintable() or "/" in value:
        raise http.ApiError(404, "not_found", "no such asset")
    return value


def asset(event: dict, owner: dict) -> dict:
    """The asset the path names, read whole from the catalog, when `owner` has it and the portal
    shows it (visibility.py); `404 not_found` otherwise."""
    return visibility.require(assets.get(owner["tenant_id"], asset_id(event)))


def asset_files(event: dict, owner: dict) -> dict:
    """The same asset through the listing's projection (library.one): state and files, without
    the client's metadata."""
    return visibility.require(library.one(owner["tenant_id"], asset_id(event)))
