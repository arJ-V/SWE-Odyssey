"""Where each kind of file is served from, and with which content type."""

from __future__ import annotations

from typing import NamedTuple

from common import config


class Store(NamedTuple):
    bucket: str
    signature: str | None = None    # botocore signature_version; None = the library's default


RENDITIONS = Store(config.RENDITIONS_BUCKET, "s3v4")
STORES = {
    "original": Store(config.INGEST_BUCKET),
    "thumb_small": Store(config.LEGACY_THUMBS_BUCKET),
}

CONTENT_TYPES = {
    "thumb_small": "image/jpeg",
    "preview": "image/jpeg",
}


def store_for(kind: str) -> Store:
    return STORES.get(kind, RENDITIONS)
