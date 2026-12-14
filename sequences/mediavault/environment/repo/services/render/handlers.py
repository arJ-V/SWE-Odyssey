"""The rendition handlers, one per profile (the profile names its handler).

A handler gets the leading bytes of the original, the asset record, the profile's params and the
tenant record, and returns the bytes of the rendition. Rendering is simulated with byte
transforms; what each kind produces is described in docs/renditions.md.
"""

from __future__ import annotations

import json

from common import watermarks


def render_thumb_small(source: bytes, asset: dict, params: dict, tenant: dict) -> bytes:
    size = int(params.get("max_bytes", 512))
    return b"MVT1" + bytes(b ^ 0x5A for b in source[:size])


def render_preview(source: bytes, asset: dict, params: dict, tenant: dict) -> bytes:
    size = int(params.get("max_bytes", 4096))
    frame = b"MVP1" + source[:size][::-1]
    mark = watermarks.digest(tenant)
    return frame + (b"\nWM:" + mark.encode() if mark else b"")


def render_waveform(source: bytes, asset: dict, params: dict, tenant: dict) -> bytes:
    points = int(params.get("points", 64))
    step = max(1, len(source) // points)
    peaks = [source[i] for i in range(0, len(source), step)][:points]
    return json.dumps({"asset_id": asset["asset_id"], "duration_ms": asset.get("duration_ms"), "peaks": peaks},
                      separators=(",", ":")).encode()


HANDLERS = {function.__name__: function for function in (render_thumb_small, render_preview, render_waveform)}
