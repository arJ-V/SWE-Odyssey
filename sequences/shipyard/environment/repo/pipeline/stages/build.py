"""build: package the service and store the artifact under its checksum."""

from __future__ import annotations

import base64
import hashlib

from botocore.exceptions import ClientError

import support
from common import aws
from pipeline.context import Artifact


def run(ctx) -> dict:
    data = support.package_service(ctx.manifest.directory)
    digest = hashlib.sha256(data).digest()
    key = f"builds/{ctx.service}/{digest.hex()}.zip"
    bucket, s3 = ctx.settings.artifact_bucket, aws.client("s3")
    try:
        s3.head_object(Bucket=bucket, Key=key)
        stored = "already stored"
    except ClientError as exc:
        if aws.error_code(exc) not in ("404", "NoSuchKey", "NotFound"):
            raise
        s3.put_object(Bucket=bucket, Key=key, Body=data, Metadata={"sha256": digest.hex(), "service": ctx.service})
        stored = "uploaded"
    ctx.artifact = Artifact(bucket=bucket, key=key, sha256=base64.b64encode(digest).decode(), size=len(data))
    return {"artifact": key, "bytes": len(data), "stored": stored}


def rollback(ctx) -> None:
    """Artifacts are content-addressed and kept; there is nothing to undo."""
