"""The export bucket, as the export function reads and writes it.

Everything an export stores is the tenant's: its records, its files, and the export's own
bookkeeping about them. All of it is written through `common/storage.py`, so a tenant with its own
key finds its export under that key like everything else it has (docs/adr/0010-tenant-keys.md).
"""

from __future__ import annotations

import json

from botocore.exceptions import ClientError

from layout import BUCKET
from common import aws, storage


def put(name: str, data: bytes, tenant: dict, content_type: str = "application/octet-stream") -> None:
    storage.put(BUCKET, name, data, tenant=tenant, content_type=content_type or "application/octet-stream")


def put_json(name: str, document, tenant: dict) -> bytes:
    data = json.dumps(document, indent=1, sort_keys=True).encode()
    put(name, data, tenant, "application/json")
    return data


def get(name: str) -> bytes | None:
    try:
        return aws.s3().get_object(Bucket=BUCKET, Key=name)["Body"].read()
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise


def get_json(name: str):
    data = get(name)
    return None if data is None else json.loads(data)


def size_of(name: str) -> int | None:
    try:
        return aws.s3().head_object(Bucket=BUCKET, Key=name)["ContentLength"]
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("NoSuchKey", "404", "NotFound"):
            return None
        raise


def names(under: str) -> list[str]:
    """Every object name under a prefix, in order."""
    found, args = [], {"Bucket": BUCKET, "Prefix": under}
    while True:
        page = aws.s3().list_objects_v2(**args)
        found += [entry["Key"] for entry in page.get("Contents", [])]
        if not page.get("IsTruncated"):
            return sorted(found)
        args["ContinuationToken"] = page["NextContinuationToken"]


def folders(under: str) -> list[str]:
    """The next level of names under a prefix, each ending in `/`."""
    found, args = [], {"Bucket": BUCKET, "Prefix": under, "Delimiter": "/"}
    while True:
        page = aws.s3().list_objects_v2(**args)
        found += [entry["Prefix"] for entry in page.get("CommonPrefixes", [])]
        if not page.get("IsTruncated"):
            return sorted(found)
        args["ContinuationToken"] = page["NextContinuationToken"]


def remove(names_: list[str]) -> None:
    for start in range(0, len(names_), 1000):
        batch = [{"Key": name} for name in names_[start:start + 1000]]
        if batch:
            aws.s3().delete_objects(Bucket=BUCKET, Delete={"Objects": batch, "Quiet": True})


def link(name: str, seconds: int) -> str:
    return aws.s3().generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": name}, ExpiresIn=seconds)
