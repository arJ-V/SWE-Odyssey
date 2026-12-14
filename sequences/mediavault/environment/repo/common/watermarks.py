"""Tenant watermarks: an image a tenant has us stamp into its previews.

The tenant record's `watermark` names the object ({"bucket": ..., "key": ...}); see
docs/data-model.md. Rendering is simulated, so "stamping" a preview appends the digest of the
watermark image to it (docs/renditions.md).
"""

from __future__ import annotations

import hashlib

from common import aws


def location(tenant: dict | None) -> tuple[str, str] | None:
    mark = (tenant or {}).get("watermark")
    if not mark:
        return None
    return mark["bucket"], mark["key"]


def digest(tenant: dict | None) -> str | None:
    """SHA-256 (hex) of the tenant's watermark image, or None when it has none. A watermark that
    cannot be read is an error: a preview is never published without the mark its tenant asked for."""
    where = location(tenant)
    if where is None:
        return None
    body = aws.s3().get_object(Bucket=where[0], Key=where[1])["Body"].read()
    return hashlib.sha256(body).hexdigest()
