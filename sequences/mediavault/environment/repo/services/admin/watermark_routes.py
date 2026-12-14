"""Watermarks: the image stamped into a tenant's previews (docs/renditions.md).

    GET    /tenants/{id}/watermark           where the tenant's watermark is, and the image if the console holds it
    PUT    /tenants/{id}/watermark           point the watermark at an image in the console's store
    DELETE /tenants/{id}/watermark           stop stamping the tenant's previews
    GET    /tenants/{id}/watermark/images    the tenant's images in the console's store
    POST   /tenants/{id}/watermark/images    store an image (and, with "use": true, point the watermark at it)

The tenant record's `watermark` is the only statement of where a tenant's watermark is: the console
reads it on every request and keeps no copy of it. Pointing it elsewhere is a change to the record
(audited); storing an image is not, and is recorded as a note. Only previews rendered after a
change carry the new mark; previews already stored keep the one they were stamped with.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json

from botocore.exceptions import ClientError

from common import audit, aws, http, storage

import branding
import console_input
import edits
import operators

WATERMARK = ("watermark",)


def _head(bucket: str, name: str) -> dict | None:
    try:
        return aws.s3().head_object(Bucket=bucket, Key=name)
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return None
        raise


def _inspect(location: dict) -> dict:
    """Size, type and SHA-256 of the image at `location` (in the console's store)."""
    try:
        response = aws.s3().get_object(Bucket=location["bucket"], Key=location["key"])
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return {"readable": False, "error": "missing"}
        return {"readable": False, "error": exc.response["Error"]["Code"]}
    body = response["Body"].read()
    return {"readable": True, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(),
            "content_type": response.get("ContentType"), "version_id": response.get("VersionId"),
            "last_modified": response["LastModified"].isoformat() if response.get("LastModified") else None}


def show(event: dict) -> dict:
    operators.operator(event)
    record = edits.tenant(event)
    location = record.get("watermark")
    answer = {"tenant_id": record["tenant_id"], "watermark": location or None, "held": branding.held(location)}
    if answer["held"]:
        answer["image"] = _inspect(location)
    return http.respond(200, answer)


def _stored(tenant_id: str) -> list[dict]:
    images = []
    for page in aws.s3().get_paginator("list_objects_v2").paginate(Bucket=branding.BUCKET,
                                                                    Prefix=branding.tenant_images(tenant_id)):
        for item in page.get("Contents", []):
            parsed = branding.parse(item["Key"])
            if parsed and parsed["tenant_id"] == tenant_id:
                images.append(dict(parsed, key=item["Key"], bytes=item["Size"],
                                   stored_at=item["LastModified"].isoformat()))
    return sorted(images, key=lambda image: image["stored_at"])


def images(event: dict) -> dict:
    operators.operator(event)
    record = edits.tenant(event)
    current = record.get("watermark") or {}
    found = [dict(image, in_use=branding.held(current) and current.get("key") == image["key"])
             for image in _stored(record["tenant_id"])]
    return http.respond(200, {"tenant_id": record["tenant_id"], "bucket": branding.BUCKET, "images": found})


def _point(record: dict, body: dict, location: dict, *, operator: str, reason: str, details: dict,
           status: int = 200) -> dict:
    current = edits.at(record, WATERMARK)
    before = console_input.expected(body, current)
    return edits.apply(record, [audit.Change(WATERMARK, before, location)], operator=operator, reason=reason,
                       action="watermark.use", details=details, status=status)


def upload(event: dict) -> dict:
    operator = operators.operator(event)
    record = edits.tenant(event)
    body = http.json_body(event)
    reason = operators.reason(body)
    content_type = body.get("content_type")
    try:
        data = base64.b64decode(body.get("data") or "", validate=True)
    except (binascii.Error, TypeError) as exc:
        raise http.ApiError(400, "bad_image", "data is the image, base64-encoded") from exc
    try:
        digest = branding.check_image(data, content_type)
    except branding.BadImage as exc:
        raise http.ApiError(400, "bad_image", str(exc)) from exc
    name = branding.image_name(record["tenant_id"], digest, content_type)
    reused = _head(branding.BUCKET, name) is not None
    if not reused:
        storage.put(branding.BUCKET, name, data, tenant=record, content_type=content_type,
                    tags={"mv-stored-by": operator})
        audit.note(audit.tenant_subject(record["tenant_id"]), "watermark.image.store", operator=operator,
                   reason=reason, details={"bucket": branding.BUCKET, "key": name, "sha256": digest, "bytes": len(data)})
    image = {"sha256": digest, "bucket": branding.BUCKET, "key": name, "bytes": len(data),
             "content_type": content_type, "reused": reused}
    if body.get("use") is True:
        answer = _point(record, body, {"bucket": branding.BUCKET, "key": name}, operator=operator, reason=reason,
                        details={"sha256": digest}, status=201)
        return http.respond(answer["statusCode"], dict(json.loads(answer["body"]), image=image))
    return http.respond(201, {"tenant_id": record["tenant_id"], "image": image})


def use(event: dict) -> dict:
    operator = operators.operator(event)
    record = edits.tenant(event)
    body = http.json_body(event)
    reason = operators.reason(body)
    digest = console_input.digest(body.get("sha256"))
    matches = [image for image in _stored(record["tenant_id"]) if image["sha256"] == digest]
    if not matches:
        raise http.ApiError(404, "unknown_image", "the console holds no image with that sha256 for this tenant; "
                                                  "store it first (POST /tenants/{id}/watermark/images)")
    return _point(record, body, {"bucket": branding.BUCKET, "key": matches[0]["key"]}, operator=operator,
                  reason=reason, details={"sha256": digest})


def clear(event: dict) -> dict:
    operator = operators.operator(event)
    record = edits.tenant(event)
    body = http.json_body(event)
    reason = operators.reason(body)
    current = edits.at(record, WATERMARK)
    if current is audit.ABSENT:
        return http.respond(200, {"tenant_id": record["tenant_id"], "unchanged": True, "tenant": record})
    before = console_input.expected(body, current)
    return edits.apply(record, [audit.Change(WATERMARK, before, audit.ABSENT)], operator=operator, reason=reason,
                       action="watermark.clear")


ROUTES = {
    ("GET", "/tenants/{id}/watermark"): show,
    ("PUT", "/tenants/{id}/watermark"): use,
    ("DELETE", "/tenants/{id}/watermark"): clear,
    ("GET", "/tenants/{id}/watermark/images"): images,
    ("POST", "/tenants/{id}/watermark/images"): upload,
}
