"""What the probe learns about an uploaded object from its headers.

Media inspection is simulated: the duration of a video or audio file is derived from its size.
"""

from __future__ import annotations

from common import config


def duration_ms(media_type: str, size_bytes: int) -> int | None:
    if media_type not in ("video", "audio"):
        return None
    return 1000 + size_bytes % 59000


def inspect(head: dict) -> dict:
    content_type = (head.get("ContentType") or "application/octet-stream").split(";")[0].strip().lower()
    media_type = content_type.split("/")[0]
    size = int(head.get("ContentLength") or 0)
    problem = None
    if media_type not in config.MEDIA_TYPES:
        problem = "unsupported_type"
    elif size == 0:
        problem = "empty"
    elif size > config.MAX_ASSET_BYTES:
        problem = "too_large"
    return {"content_type": content_type, "media_type": media_type, "size_bytes": size,
            "duration_ms": duration_ms(media_type, size), "problem": problem}
