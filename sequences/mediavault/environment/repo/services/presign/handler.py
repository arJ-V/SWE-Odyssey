"""mv-presign: the upload API (UploadAPI).

    POST /assets                           register an upload, answer with a presigned PUT
    POST /assets/{id}/multipart            switch the upload to multipart, answer with part URLs
    POST /assets/{id}/multipart/complete   assemble the parts
    GET  /assets                           the tenant's assets
    GET  /assets/{id}                      one asset

Every request names its tenant in the X-Tenant-Id header. See docs/api.md.
"""

from __future__ import annotations

import uuid
from urllib.parse import urlencode

import multipart
import validation
from common import assets, aws, config, http, keys, storage, tenants, views


def _tenant(event: dict) -> dict:
    tenant = tenants.get(http.tenant_id(event))
    if tenant is None:
        raise http.ApiError(404, "unknown_tenant", "no such tenant")
    return tenant


def _asset(event: dict, tenant: dict) -> dict:
    asset = assets.get(tenant["tenant_id"], http.path_parameter(event, "id"))
    if asset is None:
        raise http.ApiError(404, "not_found", "no such asset")
    return asset


def create_asset(event: dict) -> dict:
    tenant = _tenant(event)
    request = validation.upload_request(http.json_body(event))
    asset_id = f"ast-{uuid.uuid4().hex[:20]}"
    key = keys.original_key(tenant["tenant_id"], asset_id, request["filename"])
    record = assets.create({
        "tenant_id": tenant["tenant_id"],
        "asset_id": asset_id,
        "state": "uploaded",
        "original_name": request["filename"],
        "original_key": key,
        "content_type": request["content_type"],
        "declared_size": request.get("size_bytes"),
        "metadata": request["metadata"],
        "rendition_sizes": {},
    })
    headers = {"Content-Type": request["content_type"], **storage.encryption_headers(tenant)}
    params = {"Bucket": config.INGEST_BUCKET, "Key": key, "ContentType": request["content_type"],
              **storage.encryption(tenant)}
    if request["drill"]:
        # drill switches travel as object tags (docs/runbooks/drills.md)
        params["Tagging"] = headers["x-amz-tagging"] = urlencode(request["drill"])
    url = aws.s3().generate_presigned_url("put_object", ExpiresIn=config.UPLOAD_TTL_SEC, Params=params)
    return http.respond(201, {
        "asset_id": asset_id,
        "state": record["state"],
        "upload": {"method": "PUT", "url": url, "headers": headers, "expires_in": config.UPLOAD_TTL_SEC},
    })


def start_multipart(event: dict) -> dict:
    tenant = _tenant(event)
    asset = _asset(event, tenant)
    if asset["state"] != "uploaded":
        raise http.ApiError(409, "not_uploadable", f"the asset is {asset['state']}")
    parts = validation.part_count(http.json_body(event))
    return http.respond(200, multipart.start(asset, parts, tenant))


def complete_multipart(event: dict) -> dict:
    tenant = _tenant(event)
    asset = _asset(event, tenant)
    request = validation.completion(http.json_body(event))
    multipart.complete(asset, request["upload_id"], request["parts"])
    return http.respond(200, {"asset_id": asset["asset_id"], "state": asset["state"]})


def list_assets(event: dict) -> dict:
    tenant = _tenant(event)
    return http.respond(200, {"assets": [views.summary(a) for a in assets.list_for_tenant(tenant["tenant_id"])]})


def get_asset(event: dict) -> dict:
    tenant = _tenant(event)
    return http.respond(200, views.summary(_asset(event, tenant)))


ROUTES = {
    ("POST", "/assets"): create_asset,
    ("POST", "/assets/{id}/multipart"): start_multipart,
    ("POST", "/assets/{id}/multipart/complete"): complete_multipart,
    ("GET", "/assets"): list_assets,
    ("GET", "/assets/{id}"): get_asset,
}


def handler(event, context):
    try:
        action = ROUTES.get(http.route(event))
        if action is None:
            raise http.ApiError(404, "no_route", "no such route")
        return action(event)
    except http.ApiError as exc:
        return http.error(exc)
