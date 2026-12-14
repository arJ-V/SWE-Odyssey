"""The container header at the start of every original.

Media in this environment is simulated. An original is a short header followed by the payload;
clients write the header (tools/upload.py, the SDKs), and the probe reads it to learn what the
file is (services/probe/inspect_media.py). The header is 16 bytes:

    offset  size  field
    0       4     magic, b"MVS1"
    4       1     media type: b"v" video, b"i" image, b"a" audio
    5       4     duration in milliseconds, unsigned, big-endian (0 for images)
    9       2     frame width in pixels, big-endian (0 for audio)
    11      2     frame height in pixels, big-endian (0 for audio)
    13      3     reserved, zero

Anything else at the start of a file is a container this system does not support.
"""

from __future__ import annotations

import struct

MAGIC = b"MVS1"
SIZE = 16
CODES = {"video": b"v", "image": b"i", "audio": b"a"}
_LAYOUT = struct.Struct(">4sc I H H 3x")


class UnsupportedContainer(ValueError):
    """The bytes do not start with a header this system reads."""


def header(media_type: str, duration_ms: int = 0, width: int = 0, height: int = 0) -> bytes:
    if media_type not in CODES:
        raise ValueError(f"no container code for media type {media_type!r}")
    return _LAYOUT.pack(MAGIC, CODES[media_type], int(duration_ms), int(width), int(height))


def parse(data: bytes) -> dict:
    """{"media_type", "duration_ms", "width", "height"} of a header; raises UnsupportedContainer."""
    if len(data) < SIZE:
        raise UnsupportedContainer(f"{len(data)} bytes is shorter than a container header")
    magic, code, duration, width, height = _LAYOUT.unpack(data[:SIZE])
    if magic != MAGIC:
        raise UnsupportedContainer(f"unknown container {magic!r}")
    media = {value: name for name, value in CODES.items()}.get(code)
    if media is None:
        raise UnsupportedContainer(f"unknown media type code {code!r}")
    return {"media_type": media, "duration_ms": duration if media != "image" else None,
            "width": width or None, "height": height or None}
