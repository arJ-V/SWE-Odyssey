"""mv-deliver: the delivery API (DeliveryAPI).

    GET /assets/{id}/renditions/{kind}   a time-limited download link for one file of an asset

`kind` is a rendition kind or `original`. The answer carries the link, how long it is valid and
the content type the file is served with. See docs/api.md.
"""

from __future__ import annotations

import boto3
from botocore.config import Config

import stores
from common import assets, config, http, keys, profiles

DELIVERABLE = ("ready", "partial")
_signers: dict[str, object] = {}


def _signer(store: stores.Store):
    if store.bucket not in _signers:
        options = {"region_name": config.REGION, "s3": {"addressing_style": "path"}}
        if store.signature:
            options["signature_version"] = store.signature
        _signers[store.bucket] = boto3.client("s3", endpoint_url=config.ENDPOINT, config=Config(**options))
    return _signers[store.bucket]


def _link(store: stores.Store, key: str, content_type: str | None) -> str:
    params = {"Bucket": store.bucket, "Key": key}
    if content_type:
        params["ResponseContentType"] = content_type
    return _signer(store).generate_presigned_url("get_object", Params=params, ExpiresIn=config.LINK_TTL_SEC)


def _original(asset: dict) -> tuple[str, str | None]:
    name = keys.parse(asset["original_key"]).filename
    return keys.original_key(asset["tenant_id"], asset["asset_id"], name), asset.get("content_type")


def _rendition(asset: dict, kind: str) -> tuple[str, str | None]:
    profile = profiles.get(kind)
    if profile is None:
        raise http.ApiError(404, "unknown_kind", f"no rendition kind {kind}")
    key = asset.get(profile["catalog_field"])
    if not key:
        raise http.ApiError(404, "rendition_not_found", f"the asset has no {kind}")
    return key, stores.CONTENT_TYPES.get(kind)


def link(event: dict) -> dict:
    tenant_id = http.tenant_id(event)
    kind = http.path_parameter(event, "kind")
    asset = assets.get(tenant_id, http.path_parameter(event, "id"))
    if asset is None:
        raise http.ApiError(404, "not_found", "no such asset")
    if asset["state"] not in DELIVERABLE:
        raise http.ApiError(409, "not_ready", f"the asset is {asset['state']}")
    if kind == keys.ORIGINAL:
        key, content_type = _original(asset)
    else:
        key, content_type = _rendition(asset, kind)
    return http.respond(200, {
        "asset_id": asset["asset_id"], "kind": kind, "url": _link(stores.store_for(kind), key, content_type),
        "content_type": content_type, "expires_in": config.LINK_TTL_SEC})


def handler(event, context):
    try:
        if http.route(event) != ("GET", "/assets/{id}/renditions/{kind}"):
            raise http.ApiError(404, "no_route", "no such route")
        return link(event)
    except http.ApiError as exc:
        return http.error(exc)
