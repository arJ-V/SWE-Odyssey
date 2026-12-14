"""mv-deliver: the delivery API (DeliveryAPI).

    GET /assets/{id}/renditions/{kind}   a time-limited download link for one file of an asset

`kind` is a rendition kind or `original`. The answer carries the link, how long it is valid and
the content type the file is served with. See docs/api.md.
"""

from __future__ import annotations

from common import assets, aws, config, http, keys, profiles

DELIVERABLE = ("ready", "partial")


def _link(bucket: str, key: str, content_type: str | None) -> str:
    """A presigned GET, signed by the shared client (Signature Version 4, which objects under a KMS
    key need) and valid for config.LINK_TTL_SEC. Only the host header is signed, so any client can
    use it."""
    params = {"Bucket": bucket, "Key": key}
    if content_type:
        params["ResponseContentType"] = content_type
    return aws.s3().generate_presigned_url("get_object", Params=params, ExpiresIn=config.LINK_TTL_SEC)


def _target(asset: dict, kind: str) -> tuple[str, str, str | None]:
    """(bucket, key, content type) of the file to serve. Keys are read from the record, never
    rebuilt: the record is the only place that knows where an asset's files are."""
    if kind == keys.ORIGINAL:
        if not asset.get("original_key"):
            raise http.ApiError(404, "rendition_not_found", "the asset has no original")
        return config.INGEST_BUCKET, asset["original_key"], asset.get("content_type")
    profile = profiles.get(kind)
    if profile is None:
        raise http.ApiError(404, "unknown_kind", f"no rendition kind {kind}")
    key = asset.get(profile["catalog_field"])
    if not key:
        raise http.ApiError(404, "rendition_not_found", f"the asset has no {kind}")
    return profile.get("bucket") or config.RENDITIONS_BUCKET, key, profile["content_type"]


def link(event: dict) -> dict:
    tenant_id = http.tenant_id(event)
    kind = http.path_parameter(event, "kind")
    asset = assets.get(tenant_id, http.path_parameter(event, "id"))
    if asset is None:
        raise http.ApiError(404, "not_found", "no such asset")
    if asset["state"] not in DELIVERABLE:
        raise http.ApiError(409, "not_ready", f"the asset is {asset['state']}")
    bucket, key, content_type = _target(asset, kind)
    return http.respond(200, {
        "asset_id": asset["asset_id"], "kind": kind, "url": _link(bucket, key, content_type),
        "content_type": content_type, "expires_in": config.LINK_TTL_SEC})


# A poster frame the client chose for the asset (its record's `poster`, a location
# `s3://<bucket>/<key>`, docs/data-model.md). Not a rendition kind: nothing renders it.
POSTER = "poster"
POSTER_TYPE = "image/jpeg"


def poster(event: dict) -> dict:
    asset = assets.get(http.tenant_id(event), http.path_parameter(event, "id"))
    if asset is None or asset["state"] not in DELIVERABLE:
        raise http.ApiError(404, "not_found", "no such asset")
    if not asset.get(POSTER):
        raise http.ApiError(404, "rendition_not_found", "the asset has no poster")
    bucket, key = keys.parse_location(asset[POSTER])
    return http.respond(200, {
        "asset_id": asset["asset_id"], "kind": POSTER, "url": _link(bucket, key, POSTER_TYPE),
        "content_type": POSTER_TYPE, "expires_in": config.LINK_TTL_SEC})


def handler(event, context):
    try:
        if http.route(event) != ("GET", "/assets/{id}/renditions/{kind}"):
            raise http.ApiError(404, "no_route", "no such route")
        if http.path_parameter(event, "kind") == POSTER:
            return poster(event)
        return link(event)
    except http.ApiError as exc:
        return http.error(exc)
