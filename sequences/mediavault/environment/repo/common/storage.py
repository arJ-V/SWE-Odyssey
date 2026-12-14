"""Writing objects for a tenant.

A tenant may bring its own KMS key (`kms_alias` on the tenant record, docs/adr/0010-tenant-keys.md).
Everything stored for such a tenant, originals and renditions alike, is encrypted with that key;
everything else uses the bucket's default encryption. Code that writes a tenant's objects goes
through the functions below, so the choice is made in one place.
"""

from __future__ import annotations

from urllib.parse import urlencode

from common import aws


def encryption(tenant: dict | None) -> dict:
    """PutObject / CreateMultipartUpload parameters that apply the tenant's key, if it has one."""
    alias = (tenant or {}).get("kms_alias")
    return {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": alias} if alias else {}


def encryption_headers(tenant: dict | None) -> dict:
    """The same, as the headers a client sends with a presigned PUT."""
    alias = (tenant or {}).get("kms_alias")
    return {"x-amz-server-side-encryption": "aws:kms",
            "x-amz-server-side-encryption-aws-kms-key-id": alias} if alias else {}


def put(bucket: str, key: str, data: bytes, *, tenant: dict | None, content_type: str = "application/octet-stream",
        tags: dict | None = None) -> dict:
    """Store one object for a tenant. Returns the storage service's answer."""
    params = dict(Bucket=bucket, Key=key, Body=data, ContentType=content_type, **encryption(tenant))
    if tags:
        params["Tagging"] = urlencode(tags)
    return aws.s3().put_object(**params)
