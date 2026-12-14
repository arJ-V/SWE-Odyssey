"""The console's image store: watermark images uploaded through the console.

Images are kept in the branding bucket, one object per image, named by the SHA-256 of its bytes
(docs/adr/0004-content-identity.md) under the tenant it belongs to:

    watermark/<tenant>/<sha256>.<png|jpeg>

They are tenants' images, not asset files, so the asset key grammar (docs/adr/0002-key-grammar.md)
does not describe them; this module is the one place their names are made and read. Naming by
content makes an upload repeatable (the same image twice is one object) and lets a tenant's
watermark be pointed back at any image it used before. An image of a tenant with its own key is
stored under that key, like everything else of the tenant (common/storage.py).

The tenant record's `watermark` ({"bucket", "key"}) is what previews are stamped with
(common/watermarks.py). The console changes it only to point at an image in this store; it reads
it wherever it points.
"""

from __future__ import annotations

import hashlib
import re

BUCKET = "mv-branding"
MAX_IMAGE_BYTES = 512 * 1024
FORMATS = {
    "image/png": {"extension": "png", "magic": b"\x89PNG\r\n\x1a\n"},
    "image/jpeg": {"extension": "jpeg", "magic": b"\xff\xd8\xff"},
}
_NAME = re.compile(r"^watermark/(t-[a-z0-9-]+)/([0-9a-f]{64})\.(png|jpeg)$")


class BadImage(ValueError):
    """The bytes are not an image the console stores."""


def check_image(data: bytes, content_type: str) -> str:
    """The SHA-256 (hex) of an acceptable image; raises BadImage otherwise."""
    fmt = FORMATS.get(content_type)
    if fmt is None:
        raise BadImage(f"watermarks are {' or '.join(FORMATS)}, not {content_type}")
    if not data:
        raise BadImage("the image is empty")
    if len(data) > MAX_IMAGE_BYTES:
        raise BadImage(f"the image is {len(data)} bytes; watermarks are at most {MAX_IMAGE_BYTES}")
    if not data.startswith(fmt["magic"]):
        raise BadImage(f"the bytes are not {content_type}")
    return hashlib.sha256(data).hexdigest()


def image_name(tenant_id: str, digest: str, content_type: str) -> str:
    return f"watermark/{tenant_id}/{digest}.{FORMATS[content_type]['extension']}"


def tenant_images(tenant_id: str) -> str:
    """The name prefix under which a tenant's images are kept."""
    return f"watermark/{tenant_id}/"


def parse(name: str) -> dict | None:
    """{"tenant_id", "sha256", "content_type"} of an image name made by image_name(), or None."""
    match = _NAME.match(name)
    if not match:
        return None
    content_type = next(t for t, f in FORMATS.items() if f["extension"] == match.group(3))
    return {"tenant_id": match.group(1), "sha256": match.group(2), "content_type": content_type}


def held(location: dict | None) -> bool:
    """Whether a watermark location is in the console's store (which the console can inspect)."""
    return bool(location) and location.get("bucket") == BUCKET
