"""The seed library: three tenants and their assets, the same on every deploy.

Most assets are finished (`ready`, with every rendition that applies to them). A smaller group
of recorded interviews with long transcripts in their metadata is in `rendering`.
"""

from __future__ import annotations

import hashlib

TENANTS = [
    {"tenant_id": "t-aurora", "name": "Aurora Films", "plan": "studio", "quota_bytes": 64 * 1024 * 1024},
    {"tenant_id": "t-borealis", "name": "Borealis Newsroom", "plan": "team", "quota_bytes": 24 * 1024 * 1024},
    {"tenant_id": "t-cascade", "name": "Cascade Audio", "plan": "team", "quota_bytes": 24 * 1024 * 1024},
]

# tenant -> (media type, how many finished assets)
LIBRARY = {
    "t-aurora": (("video", 28), ("image", 12)),
    "t-borealis": (("image", 24), ("video", 16)),
    "t-cascade": (("audio", 30), ("video", 10)),
}
# tenant -> how many interview recordings with long transcripts
TRANSCRIBED = {"t-aurora": 10, "t-borealis": 7, "t-cascade": 7}

FORMATS = {"video": ("reel", "mov", "video/quicktime"), "image": ("still", "jpg", "image/jpeg"),
           "audio": ("session", "wav", "audio/wav")}
RENDITION_BYTES = {"thumb_small": 300, "preview": 2000, "waveform": 420}
DEFAULT_RENDITION_BYTES = 640
DAY = 86400


def blob(label: str, size: int) -> bytes:
    return hashlib.shake_256(label.encode()).digest(size)


def number(label: str, modulo: int) -> int:
    return int.from_bytes(hashlib.sha256(label.encode()).digest()[:6], "big") % modulo


def asset_id(tenant_id: str, label: str) -> str:
    return "ast-" + hashlib.sha256(f"{tenant_id}/{label}".encode()).hexdigest()[:20]


def transcript(label: str) -> str:
    lines, size, n = [], 0, 0
    target = 132 * 1024 + number(label, 8 * 1024)
    while size < target:
        line = f"[{n // 60:02d}:{n % 60:02d}] {hashlib.sha256(f'{label}/{n}'.encode()).hexdigest()} "
        lines.append(line)
        size += len(line)
        n += 7
    return "".join(lines)


def assets() -> list[dict]:
    """One entry per seeded asset: identity, content parameters and the state it is seeded in."""
    planned = []
    for tenant_id, groups in LIBRARY.items():
        for media_type, count in groups:
            stem, extension, content_type = FORMATS[media_type]
            for index in range(1, count + 1):
                label = f"{stem}-{index:03d}"
                planned.append({
                    "tenant_id": tenant_id, "asset_id": asset_id(tenant_id, label), "label": label,
                    "filename": f"{label}.{extension}", "content_type": content_type, "media_type": media_type,
                    "size_bytes": 2048 + number(f"{tenant_id}/{label}/size", 20000), "state": "ready",
                    "age_sec": (2 + number(f"{tenant_id}/{label}/age", 88)) * DAY,
                    "metadata": {"title": label.replace("-", " ").title(), "source": "library-import"},
                })
        stem, extension, content_type = FORMATS["audio"]
        for index in range(1, TRANSCRIBED[tenant_id] + 1):
            label = f"interview-{index:03d}"
            planned.append({
                "tenant_id": tenant_id, "asset_id": asset_id(tenant_id, label), "label": label,
                "filename": f"{label}.{extension}", "content_type": content_type, "media_type": "audio",
                "size_bytes": 4096 + number(f"{tenant_id}/{label}/size", 12000), "state": "rendering",
                "age_sec": 3 * 3600 + number(f"{tenant_id}/{label}/age", 5 * 3600),
                "metadata": {"title": label.replace("-", " ").title(), "source": "newsroom-sync",
                             "transcript": transcript(f"{tenant_id}/{label}")},
            })
    return planned
