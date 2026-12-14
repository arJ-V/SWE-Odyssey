"""What the probe learns about an uploaded object: its headers and its container header.

Media inspection is simulated. Every original starts with a container header
(common/container.py) that gives its media type, duration and frame size; the probe reads the
first bytes of the object and believes what the header says.
"""

from __future__ import annotations

from common import config, container


def inspect(head: dict, leading: bytes) -> dict:
    """`head` is the object's HeadObject answer, `leading` its first container.SIZE bytes."""
    content_type = (head.get("ContentType") or "application/octet-stream").split(";")[0].strip().lower()
    media_type = content_type.split("/")[0]
    size = int(head.get("ContentLength") or 0)
    problem, info = None, {}
    if media_type not in config.MEDIA_TYPES:
        problem = "unsupported_type"
    elif size == 0:
        problem = "empty"
    elif size > config.MAX_ASSET_BYTES:
        problem = "too_large"
    else:
        try:
            info = container.parse(leading)
        except container.UnsupportedContainer:
            problem = "unsupported_container"
        else:
            if info["media_type"] != media_type:
                problem = "unsupported_container"
    duration = info.get("duration_ms") if media_type in ("video", "audio") else None
    return {"content_type": content_type, "media_type": media_type, "size_bytes": size,
            "duration_ms": duration, "width": info.get("width"), "height": info.get("height"),
            "problem": problem}
