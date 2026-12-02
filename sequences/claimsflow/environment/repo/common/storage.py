"""Claim documents in the documents bucket (docs/runbooks/documents.md)."""

from __future__ import annotations

from common import config

FORM_EXPIRES_SEC = 900


def upload_form(key: str, content_type: str) -> dict:
    """A form the claimant's browser posts to storage to upload one document to `key`.

    Returns {"url", "fields"}: post the fields as form fields, followed by the file as `file`.
    """
    return config.client("s3").generate_presigned_post(
        config.DOCUMENTS_BUCKET, key, Fields={"Content-Type": content_type},
        Conditions=[{"Content-Type": content_type}], ExpiresIn=FORM_EXPIRES_SEC)


def documents(claim_id: str) -> list[dict]:
    out = config.client("s3").list_objects_v2(Bucket=config.DOCUMENTS_BUCKET, Prefix=f"claims/{claim_id}/")
    return [{"key": o["Key"], "size": o["Size"]} for o in out.get("Contents", [])]
