"""Statement objects in S3."""

from __future__ import annotations

import hashlib

from common import aws, settings

CONTENT_TYPES = {"json": "application/json", "csv": "text/csv"}


def key_for(account_id: str, date: str, extension: str, body: bytes) -> str:
    digest = hashlib.sha256(body).hexdigest()[:8]
    return f"statements/{account_id}/{date}-{digest}.{extension}"


def put(account_id: str, date: str, extension: str, body: bytes) -> str:
    """Store one rendering of a statement and return its key (the key carries a digest of the content,
    so an unchanged rendering lands on the object it already has)."""
    key = key_for(account_id, date, extension, body)
    aws.client("s3").put_object(Bucket=settings.STATEMENTS_BUCKET, Key=key, Body=body, ContentType=CONTENT_TYPES[extension])
    return key
