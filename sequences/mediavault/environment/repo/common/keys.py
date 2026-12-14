"""Object keys. Every key in the ingest and rendition buckets is built and taken apart here.

    tenants/<tenant>/assets/<asset_id>/<kind>/<file>

`kind` is `original` for the uploaded file and the rendition kind for derived files. Code that
needs a key calls one of the functions below; code that receives a key calls parse(). See
docs/adr/0002-key-grammar.md.
"""

from __future__ import annotations

from typing import NamedTuple

ROOT = "tenants"
ORIGINAL = "original"


class Key(NamedTuple):
    tenant_id: str
    asset_id: str
    kind: str
    filename: str


class BadKey(ValueError):
    """The key does not follow the grammar."""


def tenant_prefix(tenant_id: str) -> str:
    return f"{ROOT}/{tenant_id}/"


def asset_prefix(tenant_id: str, asset_id: str) -> str:
    return f"{ROOT}/{tenant_id}/assets/{asset_id}/"


def original_key(tenant_id: str, asset_id: str, filename: str) -> str:
    return f"{asset_prefix(tenant_id, asset_id)}{ORIGINAL}/{filename}"


def rendition_key(tenant_id: str, asset_id: str, kind: str, filename: str) -> str:
    return f"{asset_prefix(tenant_id, asset_id)}{kind}/{filename}"


def parse(key: str) -> Key:
    parts = key.split("/")
    if len(parts) < 6 or parts[0] != ROOT or parts[2] != "assets" or not all(parts[:5]):
        raise BadKey(key)
    return Key(tenant_id=parts[1], asset_id=parts[3], kind=parts[4], filename="/".join(parts[5:]))


def location(bucket: str, key: str) -> str:
    """How a record names an object kept outside the asset's own files: `s3://<bucket>/<key>`."""
    return f"s3://{bucket}/{key}"


def parse_location(value: str) -> tuple[str, str]:
    """(bucket, key) of a location written by location(); BadKey otherwise."""
    if not isinstance(value, str) or not value.startswith("s3://") or "/" not in value[5:]:
        raise BadKey(value)
    bucket, key = value[5:].split("/", 1)
    if not bucket or not key:
        raise BadKey(value)
    return bucket, key
