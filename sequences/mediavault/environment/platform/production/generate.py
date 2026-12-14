#!/usr/bin/env python3
"""mediavault's production world, generated in an image build stage (never committed, never in main).

    python3 generate.py --seed 20260302 --out /out          tables, objects, KMS keys and queues to restore
    python3 generate.py --seed 20260302 --facts facts.json  the graders' ground truth (testing/ only)

Production time is 2026-03-02T09:00Z. Fourteen tenants, about 1,300 assets and their objects, the
first release's records (2024) in the shape that release wrote, the first release's thumbnail
bucket, tenant contracts, a tenant key, watermarks, objects that no record names, a group of
assets stuck in `rendering`, and the release ledger. The restore (restore.py, a LocalStack ready
hook) writes it at every LocalStack start.

Everything is a function of --seed: the same seed gives byte-identical output on Python 3.9+.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import random
import struct
import sys
from pathlib import Path

T0 = int(dt.datetime(2026, 3, 2, 9, 0, tzinfo=dt.timezone.utc).timestamp())
DAY = 86400
REGION, ACCOUNT = "us-east-1", "000000000000"

INGEST, RENDITIONS, LEGACY = "mv-ingest", "mv-renditions", "mv-legacy-thumbs"
CONTENT_ALIAS, CIRRUS_ALIAS = "alias/mv-content", "alias/mv-tenant-cirrus"
KEYS = {CONTENT_ALIAS: "4b9d7f2e-1c3a-4e8b-9a6d-2f0c5e7b1a93", CIRRUS_ALIAS: "c7e2a915-6b4d-4f0e-8d3c-9a1b7e5f2c40"}

TABLES = {
    "assets": {"key": ["tenant_id", "S"], "sort": ["asset_id", "S"], "indexes": [{"name": "by-asset", "key": ["asset_id", "S"]}]},
    "tenants": {"key": ["tenant_id", "S"]},
    "ops_applied": {"key": ["number", "S"]},
}

# kind -> (catalog field, file name, bucket); what the current release renders, by media type
PROFILES = {
    "preview": ("preview_key", "preview.webp", RENDITIONS),
    "thumb_small": ("thumb_small_key", "thumb.jpg", LEGACY),
    "waveform": ("waveform_key", "waveform.json", RENDITIONS),
}
APPLIES = {"video": ("preview", "thumb_small", "waveform"), "image": ("preview", "thumb_small"), "audio": ("waveform",)}
FORMATS = {"video": (("mov", "video/quicktime"), ("mp4", "video/mp4")), "image": (("jpg", "image/jpeg"), ("png", "image/png")),
           "audio": (("wav", "audio/wav"), ("mp3", "audio/mpeg"))}
STEMS = {"video": ("reel", "clip", "interview", "broll", "promo", "segment", "rushes"),
         "image": ("still", "photo", "poster", "frame", "portrait", "cover"),
         "audio": ("session", "voiceover", "podcast", "stem", "ambience", "mixdown")}

# tenant id, name, plan, current-release (video, image, audio), first-release (video, image, audio), utilisation
TENANTS = [
    ("t-aurora", "Aurora Films", "studio", (34, 30, 10), (50, 125, 25), 0.62),
    ("t-borealis", "Borealis Newsroom", "studio", (30, 40, 8), (40, 128, 12), 0.71),
    ("t-cascade", "Cascade Audio", "team", (12, 14, 40), (20, 60, 60), None),
    ("t-cirrus", "Cirrus Health", "enterprise", (40, 50, 20), (0, 0, 0), 0.48),
    ("t-dunmore", "Dunmore Records", "team", (14, 16, 30), (0, 0, 0), 0.66),
    ("t-elmwood", "Elmwood Legal Media", "team", (16, 30, 6), (0, 0, 0), 0.55),
    ("t-fathom", "Fathom Diving", "team", (18, 20, 4), (0, 0, 0), 0.74),
    ("t-glint", "Glint Studios", "studio", (20, 18, 6), (0, 0, 0), 0.58),
    ("t-harbor", "Harbor Museum", "team", (6, 34, 2), (0, 0, 0), 0.43),
    ("t-ivory", "Ivory Weddings", "team", (14, 24, 2), (0, 0, 0), 0.80),
    ("t-juniper", "Juniper Schools", "team", (16, 10, 10), (0, 0, 0), 0.52),
    ("t-kestrel", "Kestrel Sports", "studio", (26, 14, 2), (0, 0, 0), 0.69),
    ("t-lumen", "Lumen Church Media", "team", (10, 6, 18), (0, 0, 0), 0.47),
    ("t-meridian", "Meridian Travel", "team", (12, 28, 2), (0, 0, 0), 0.61),
]
FIRST_RELEASE = ("t-aurora", "t-borealis", "t-cascade")
WATERMARKED = ("t-borealis", "t-cascade")

CONTRACTS = {
    "t-aurora": ("2024-02-19", {"cold_originals": "billed_at_archive_rate", "invoicing": "quarterly in advance",
                                "support_tier": "priority"}),
    "t-borealis": ("2024-03-04", {"watermark": "newsroom logo on every preview", "invoicing": "monthly",
                                  "uptime": "99.9% monthly"}),
    "t-cascade": ("2024-05-27", {"invoicing": "monthly", "watermark": "studio mark on previews of published sessions"}),
    "t-cirrus": ("2025-06-12", {"cold_originals": "excluded_from_quota", "deleted_assets": "restorable for 30 days",
                                "encryption": "customer managed key (alias/mv-tenant-cirrus)",
                                "audit_log_retention": "7 years", "support_tier": "premium"}),
    "t-dunmore": ("2025-01-09", {"renditions": "excluded_from_quota until 2025-12-31 (launch offer)",
                                 "invoicing": "monthly"}),
    "t-elmwood": ("2025-03-30", {"deleted_assets_report": "sent to legal within 14 days of month end",
                                 "uptime": "99.9% monthly"}),
    "t-fathom": ("2025-04-14", {"storage_overage": "billed at 0.02 USD per GB-month", "uptime": "99.5% monthly"}),
    "t-glint": ("2025-05-02", {"support_response": "restore and deletion requests answered within 2 business days",
                               "invoicing": "annual"}),
    "t-ivory": ("2025-08-21", {"sso": "required for all users", "invoicing": "monthly"}),
    "t-juniper": ("2025-09-03", {"quota_alerts": "email finance at 80% and 95% of quota"}),
    "t-kestrel": ("2025-10-17", {"invoicing": "monthly"}),
    "t-lumen": ("2025-11-11", {"launch_discount": "20% off storage until 2026-06-30"}),
}

COLD = {"t-cirrus": 60, "t-aurora": 40}          # current-release originals kept in GLACIER
ORPHANS = {"t-elmwood": 90, "t-fathom": 30, "t-glint": 20}
POSTER_TENANTS = ("t-aurora", "t-borealis", "t-kestrel", "t-meridian")
POSTERS_PER_TENANT = 10                          # client-chosen poster frames, in the first release's bucket
TEST_UPLOADS_DELETED = 30                         # objects behind delete markers, no record
STUCK_LARGE, STUCK_HAND = 26, 12                  # t-cascade, in `rendering`, no execution
CASCADE_HEADROOM = 24_000                         # bytes left in t-cascade's quota once its stuck assets are done

OPS = [
    ("0001", "tenants_table", "Create the tenants table", "2024-11-04T10:12:00Z"),
    ("0002", "content_key", "Encrypt the ingest bucket with the content key", "2025-01-20T08:40:00Z"),
    ("0003", "by_asset_index", "Index assets by id for operator tools", "2025-02-03T09:05:00Z"),
    ("0004", "key_grammar", "Move originals and renditions to tenants/<tenant>/assets/<id>/<kind>/<file>",
     "2025-02-11T07:30:00Z"),
    ("0005", "rendition_sizes", "Record rendition sizes for assets rendered since the key move", "2025-04-02T08:00:00Z"),
    ("0006", "tenant_contracts", "Add contracts to tenant records", "2025-06-10T09:20:00Z"),
    ("0007", "cirrus_key", "Re-encrypt t-cirrus objects under its own key", "2025-07-15T22:10:00Z"),
    ("0008", "retention_tags", "Tag renditions with their retention class", "2025-09-01T08:15:00Z"),
    ("0009", "watermark_settings", "Move watermark settings onto the tenant record", "2025-10-06T08:45:00Z"),
    ("0010", "failure_reasons", "Set failure_reason on failed renders", "2025-11-18T09:30:00Z"),
    ("0011", "plans_2026", "2026 plans: new quotas", "2026-01-05T07:55:00Z"),
]


def iso_epoch(text: str) -> int:
    return int(dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp())


def blob(label: str, size: int) -> bytes:
    return hashlib.shake_256(label.encode()).digest(size)


def asset_id(tenant: str, label: str) -> str:
    return "ast-" + hashlib.sha256(f"{tenant}/{label}".encode()).hexdigest()[:20]


def grammar_key(tenant: str, asset: str, kind: str, filename: str) -> str:
    return f"tenants/{tenant}/assets/{asset}/{kind}/{filename}"


def mvs1(media: str, duration_ms: int, width: int, height: int) -> bytes:
    code = {"video": b"v", "image": b"i", "audio": b"a"}[media]
    return struct.pack(">4sc I H H 3x", b"MVS1", code, duration_ms if media != "image" else 0,
                       width if media != "audio" else 0, height if media != "audio" else 0)


def mvs0(media: str, width: int, height: int) -> bytes:
    """The first release's container header: fourcc, frame size, flags; no duration."""
    fourcc = {"video": b"avc1", "image": b"jpeg", "audio": b"pcm "}[media]
    return struct.pack(">4s4sHHI", b"MVS0", fourcc, width if media != "audio" else 0,
                       height if media != "audio" else 0, 0x0100)


# --- what the current release's handlers write (services/render/handlers.py) -------------------------

def render_thumb_small(source: bytes) -> bytes:
    return b"MVT1" + bytes(b ^ 0x5A for b in source[:512])


def render_preview(source: bytes, watermark: str | None) -> bytes:
    frame = b"MVP1" + source[:4096][::-1]
    return frame + (b"\nWM:" + watermark.encode() if watermark else b"")


def render_waveform(source: bytes, asset: str, duration_ms) -> bytes:
    step = max(1, len(source) // 64)
    peaks = [source[i] for i in range(0, len(source), step)][:64]
    return json.dumps({"asset_id": asset, "duration_ms": duration_ms, "peaks": peaks}, separators=(",", ":")).encode()


class World:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        self.blobs = bytearray()
        self.objects: dict[tuple[str, str], list[dict]] = {}   # (bucket, key) -> versions, oldest first
        self.markers: list[tuple[str, str]] = []                  # delete marker written after the versions
        self.assets: list[dict] = []
        self.tenants: list[dict] = []
        self.facts: dict = {"first_release": {}, "thumb_small": {}, "cold": {}, "orphans": [], "stuck": {},
                            "watermarks": {}, "legacy_keys": [], "first_release_videos": {}, "usage": {},
                            "posters": {}}
        self.watermark_digest: dict[str, str] = {}

    # --- objects --------------------------------------------------------------------------------
    def put(self, bucket: str, key: str, data: bytes, *, content_type: str = "application/octet-stream",
            tenant: str | None = None, storage_class: str | None = None, metadata: dict | None = None,
            tags: dict | None = None) -> int:
        offset = len(self.blobs)
        self.blobs += data
        version = {"offset": offset, "length": len(data), "content_type": content_type}
        if bucket in (INGEST, RENDITIONS, LEGACY):
            version["kms"] = CIRRUS_ALIAS if tenant == "t-cirrus" else (CONTENT_ALIAS if bucket == INGEST else None)
        if storage_class:
            version["storage_class"] = storage_class
        if metadata:
            version["metadata"] = metadata
        if tags:
            version["tags"] = tags
        self.objects.setdefault((bucket, key), []).append(version)
        return len(data)

    # --- tenants --------------------------------------------------------------------------------
    def watermarks(self) -> None:
        for tenant in WATERMARKED:
            key = f"watermarks/{tenant}-2024.png"
            for number, year in ((1, "2024-01"), (2, "2024-09")):
                data = b"\x89PNG\r\n\x1a\n" + blob(f"watermark/{tenant}/{year}", 1800 + 200 * number)
                self.put(LEGACY, key, data, content_type="image/png")
            self.watermark_digest[tenant] = hashlib.sha256(data).hexdigest()
            self.facts["watermarks"][tenant] = {"bucket": LEGACY, "key": key, "sha256": self.watermark_digest[tenant]}

    # --- assets ---------------------------------------------------------------------------------
    def _name(self, media: str, n: int) -> tuple[str, str, str]:
        stem = self.rng.choice(STEMS[media])
        extension, content_type = self.rng.choice(FORMATS[media])
        return f"{stem}-{n:04d}.{extension}", extension, content_type

    def _dims(self, media: str) -> tuple[int, int]:
        if media == "audio":
            return 0, 0
        return self.rng.choice(((1920, 1080), (1280, 720), (3840, 2160), (1080, 1920), (2048, 1365), (1600, 1200)))

    def _duration(self, media: str) -> int | None:
        if media == "image":
            return None
        return self.rng.randrange(8_000, 1_500_000 if media == "video" else 3_600_000)

    def current_asset(self, tenant: str, media: str, n: int, *, created: int, state: str = "ready",
                      cold: bool = False, metadata: dict | None = None, hand_rendered: bool = False) -> dict:
        name, _, content_type = self._name(media, n)
        label = f"{tenant}/current/{media}/{n}"
        aid = asset_id(tenant, label)
        width, height = self._dims(media)
        duration = self._duration(media)
        size = {"video": self.rng.randrange(20_000, 60_000), "image": self.rng.randrange(8_000, 30_000),
                "audio": self.rng.randrange(10_000, 40_000)}[media]
        original = mvs1(media, duration or 0, width, height) + blob(label, size - 16)
        okey = grammar_key(tenant, aid, "original", name)
        self.put(INGEST, okey, original, content_type=content_type, tenant=tenant,
                 storage_class="GLACIER" if cold else None)
        record = {
            "tenant_id": tenant, "asset_id": aid, "state": state, "original_name": name, "original_key": okey,
            "content_type": content_type, "media_type": media, "declared_size": len(original),
            "size_bytes": len(original), "sha256": hashlib.sha256(original).hexdigest(),
            "metadata": metadata or {"title": name.rsplit(".", 1)[0].replace("-", " ").title(),
                                     "source": self.rng.choice(("web-upload", "desktop-sync", "api"))},
            "rendition_sizes": {}, "created_at": created, "probed_at": created + 3, "updated_at": created + 4,
        }
        if duration is not None:
            record["duration_ms"] = duration
        if media != "audio":
            record["frame_width"], record["frame_height"] = width, height
        source = original[:4096]
        if state == "ready":
            for kind in APPLIES[media]:
                field, filename, bucket = PROFILES[kind]
                key = grammar_key(tenant, aid, kind, filename)
                if self.rng.random() < 0.35:     # rendered more than once: an older version stays
                    older = b"MVP1" + source[:2048][::-1] if kind == "preview" else render_thumb_small(source[8:]) \
                        if kind == "thumb_small" else render_waveform(source[16:], aid, duration)
                    self.put(bucket, key, older, tenant=tenant, tags={"mv-retention": "standard"})
                if kind == "preview":
                    data = render_preview(source, self.watermark_digest.get(tenant))
                elif kind == "thumb_small":
                    data = render_thumb_small(source)
                else:
                    data = render_waveform(source, aid, duration)
                self.put(bucket, key, data, tenant=tenant,
                         tags={"mv-retention": "legacy" if kind == "thumb_small" else "standard"})
                record[field] = key
                record["rendition_sizes"][kind] = len(data)
                if kind == "thumb_small":
                    self.facts["thumb_small"][aid] = {"tenant_id": tenant, "key": key, "size": len(data)}
            record["rendition_bytes"] = sum(record["rendition_sizes"].values())
            record.update(version=4, rendered_at=created + 9, updated_at=created + 9)
            if aid in self.facts["thumb_small"]:
                self.facts["thumb_small"][aid].update(rendition_sizes=dict(record["rendition_sizes"]),
                                                      rendition_bytes=record["rendition_bytes"])
        elif state == "failed":
            record.update(version=4, failure_reason="render_failed", updated_at=created + 30)
        elif state == "rendering":
            record.update(version=3)
            if hand_rendered:
                for kind in APPLIES[media]:
                    field, filename, bucket = PROFILES[kind]
                    key = grammar_key(tenant, aid, kind, filename)
                    self.put(bucket, key, render_waveform(source, aid, duration), tenant=tenant,
                             tags={"mv-retention": "standard"})
        self.assets.append(record)
        if cold:
            self.facts["cold"][aid] = {"tenant_id": tenant, "size": len(original)}
        return record

    def first_release_asset(self, tenant: str, media: str, n: int, *, special: dict | None = None) -> dict:
        name, extension, content_type = self._name(media, n)
        label = f"{tenant}/first/{media}/{n}"
        aid = asset_id(tenant, label)
        width, height = self._dims(media)
        size = {"video": self.rng.randrange(18_000, 50_000), "image": self.rng.randrange(6_000, 24_000),
                "audio": self.rng.randrange(9_000, 30_000)}[media]
        original = mvs0(media, width, height) + blob(label, size - 16)
        created = T0 - self.rng.randrange(450, 720) * DAY      # 2024-03 .. 2024-12
        okey = grammar_key(tenant, aid, "original", name)
        self.put(INGEST, okey, original, content_type=content_type, tenant=tenant)
        source = original[:4096]
        renditions, record = {}, {
            "tenant_id": tenant, "asset_id": aid, "state": "ready", "version": 3, "original_name": name,
            "original_key": okey, "content_type": content_type, "media_type": media,
            "metadata": {"title": name.rsplit(".", 1)[0].replace("-", " ").title(), "source": "desktop-sync"},
            "created_at": created, "rendered_at": created + 40, "updated_at": iso_epoch("2025-02-11T07:30:00Z"),
        }
        if media in ("video", "image"):
            thumb = f"t/{tenant}/{aid}/s.jpg"
            if self.rng.random() < 0.13:
                self.put(LEGACY, thumb, b"MVT0" + bytes(b ^ 0x33 for b in source[:256]), tenant=tenant,
                         content_type="image/jpeg")
            self.put(LEGACY, thumb, b"MVT0" + bytes(b ^ 0x5A for b in source[:384]), tenant=tenant,
                     content_type="image/jpeg")
            renditions["thumb"] = thumb
            self.facts["legacy_keys"].append(thumb)
            pkey = grammar_key(tenant, aid, "preview", "preview.webp")
            self.put(RENDITIONS, pkey, render_preview(source, self.watermark_digest.get(tenant)), tenant=tenant)
            renditions["thumb_large"] = pkey
            record["preview_key"] = pkey
        if media in ("video", "audio"):
            wkey = grammar_key(tenant, aid, "waveform", "waveform.json")
            self.put(RENDITIONS, wkey, render_waveform(source, aid, None), tenant=tenant)
            renditions["wave"] = wkey
            record["waveform_key"] = wkey
        record["renditions"] = renditions
        record["probe"] = self._probe(media, width, height, len(original), extension, special)
        self.assets.append(record)
        self.facts["first_release"][aid] = json.loads(json.dumps(record))
        if media == "video":
            self.facts["first_release_videos"][aid] = {
                "tenant_id": tenant, "duration": record["probe"]["format"]["duration"],
                "audio_first": record["probe"]["streams"][0]["codec_type"] == "audio"}
        return record

    def _probe(self, media: str, width: int, height: int, size: int, extension: str, special: dict | None) -> dict:
        names = {"mov": "mov,mp4,m4a,3gp,3g2,mj2", "mp4": "mov,mp4,m4a,3gp,3g2,mj2", "jpg": "image2", "png": "png_pipe",
                 "wav": "wav", "mp3": "mp3"}
        fmt = {"filename": "upload", "nb_streams": 1, "format_name": names[extension], "size": str(size),
               "probe_score": 100}
        if media == "image":
            return {"format": fmt, "streams": [{"index": 0, "codec_type": "video", "codec_name": "mjpeg" if extension == "jpg"
                                                else "png", "width": width, "height": height}]}
        seconds = (special or {}).get("seconds") or round(self.rng.randrange(20_000, 1_500_000) / 1000, 3)
        duration = f"{seconds:.6f}"
        fmt.update(duration=duration, bit_rate=str(int(size * 8 / seconds)), start_time="0.000000")
        offset = (special or {}).get("audio_offset") or self.rng.choice((0.021, 0.024, 0.016, 0.032))
        audio = {"codec_type": "audio", "codec_name": "aac" if media == "video" else "pcm_s16le", "sample_rate": "48000",
                 "channels": 2, "duration": f"{seconds - offset:.6f}"}
        if media == "audio":
            audio["duration"] = duration
            fmt["nb_streams"] = 1
            return {"format": fmt, "streams": [dict(audio, index=0)]}
        video = {"codec_type": "video", "codec_name": "h264", "width": width, "height": height,
                 "r_frame_rate": "25/1", "duration": duration}
        fmt["nb_streams"] = 2
        audio_first = (special or {}).get("audio_first", self.rng.random() < 0.5)
        streams = [audio, video] if audio_first else [video, audio]
        return {"format": fmt, "streams": [dict(s, index=i) for i, s in enumerate(streams)]}

    def transcript(self, label: str) -> str:
        target, lines, n, size = self.rng.randrange(250_000, 330_000), [], 0, 0
        while size < target:
            line = f"[{n // 3600:02d}:{n // 60 % 60:02d}:{n % 60:02d}] {hashlib.sha256(f'{label}/{n}'.encode()).hexdigest()} "
            lines.append(line)
            size += len(line)
            n += 4
        return "".join(lines)

    # --- the world ------------------------------------------------------------------------------
    def build(self) -> None:
        self.watermarks()
        for tenant, name, plan, current, first, _ in TENANTS:
            n = 0
            if tenant in FIRST_RELEASE:
                for media, count in zip(("video", "image", "audio"), first):
                    for _ in range(count):
                        n += 1
                        special = {"seconds": 754.2, "audio_first": True, "audio_offset": 0.024} if (tenant == "t-borealis" and media == "video"
                                                                               and n == 1) else None
                        self.first_release_asset(tenant, media, n, special=special)
            cold_left = COLD.get(tenant, 0)
            for media, count in zip(("video", "image", "audio"), current):
                for _ in range(count):
                    n += 1
                    created = T0 - self.rng.randrange(2, 420) * DAY - self.rng.randrange(DAY)
                    cold = cold_left > 0 and media != "audio" and created < T0 - 200 * DAY
                    if cold:
                        cold_left -= 1
                    state = "failed" if self.rng.random() < 0.02 and not cold else "ready"
                    self.current_asset(tenant, media, n, created=created, state=state, cold=cold)
            while cold_left > 0:     # not enough old ones: the rest from the newest images
                n += 1
                cold_left -= 1
                self.current_asset(tenant, "image", n, created=T0 - self.rng.randrange(200, 400) * DAY, cold=True)
        # t-cascade's newsroom-sync interviews: stuck in `rendering`, no execution
        for index in range(STUCK_LARGE + STUCK_HAND):
            hand = index >= STUCK_LARGE
            created = T0 - self.rng.randrange(3 * 3600, 9 * 3600)
            label = f"t-cascade/stuck/{index}"
            record = self.current_asset(
                "t-cascade", "audio", 900 + index, created=created, state="rendering", hand_rendered=hand,
                metadata={"title": f"Interview {index + 1:03d}", "source": "newsroom-sync",
                          "transcript": self.transcript(label)})
            self.facts["stuck"][record["asset_id"]] = {"hand_rendered": hand}
        # support's cleanup of integration test uploads removed their records, not their objects
        for tenant, count in ORPHANS.items():
            for index in range(count):
                label = f"{tenant}/itest/{index}"
                aid = asset_id(tenant, label)
                media = self.rng.choice(("video", "image", "audio"))
                key = grammar_key(tenant, aid, "original", f"itest-{index:03d}.{FORMATS[media][0][0]}")
                size = self.rng.randrange(50_000, 200_000)
                self.put(INGEST, key, mvs1(media, 5000 if media != "image" else 0, 640, 360) + blob(label, size - 16),
                         content_type=FORMATS[media][0][1], tenant=tenant)
                self.facts["orphans"].append({"tenant_id": tenant, "key": key, "size": size})
        # earlier test uploads whose objects were deleted (delete markers) with their records
        for index in range(TEST_UPLOADS_DELETED):
            tenant = ("t-harbor", "t-kestrel", "t-meridian")[index % 3]
            label = f"{tenant}/deleted-test/{index}"
            aid = asset_id(tenant, label)
            key = grammar_key(tenant, aid, "original", f"test-{index:03d}.jpg")
            self.put(INGEST, key, mvs1("image", 0, 320, 240) + blob(label, 4000), content_type="image/jpeg", tenant=tenant)
            self.markers.append((INGEST, key))
        self.posters()
        self.tenant_records()

    def posters(self) -> None:
        """Poster frames clients chose for some of their 2025-26 videos and images, kept where the old
        client portal put them: `posters/<tenant>/<asset>.jpg` in the first release's bucket."""
        rng = random.Random(4417)
        for tenant in POSTER_TENANTS:
            chosen = sorted(r["asset_id"] for r in self.assets
                            if r["tenant_id"] == tenant and r["state"] == "ready" and "renditions" not in r
                            and r["media_type"] in ("video", "image") and r["asset_id"] not in self.facts["cold"])
            for aid in rng.sample(chosen, POSTERS_PER_TENANT):
                record = next(r for r in self.assets if r["asset_id"] == aid)
                key = f"posters/{tenant}/{aid}.jpg"
                versions = 2 if rng.random() < 0.3 else 1
                for n in range(versions):
                    data = b"\xff\xd8\xff\xe0POSTER" + blob(f"poster/{aid}/{n}", rng.randrange(3_000, 9_000))
                    self.put(LEGACY, key, data, content_type="image/jpeg", tenant=tenant)
                record["poster"] = f"s3://{LEGACY}/{key}"
                self.facts["posters"][aid] = {"tenant_id": tenant, "location": record["poster"],
                                              "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}

    # --- usage ------------------------------------------------------------------------------------
    def object_size(self, bucket: str, key: str) -> int:
        return self.objects[(bucket, key)][-1]["length"]

    def truth(self, record: dict) -> int:
        """What the record holds once small thumbnails are retired, by the quota rule."""
        state = record["state"]
        if state not in ("rendering", "ready", "partial", "failed"):
            return 0
        tenant = record["tenant_id"]
        cold = record["asset_id"] in self.facts["cold"]
        total = 0 if (cold and tenant == "t-cirrus") else self.object_size(INGEST, record["original_key"])
        if state in ("ready", "partial"):
            for field, bucket in (("preview_key", RENDITIONS), ("waveform_key", RENDITIONS)):
                if record.get(field):
                    total += self.object_size(bucket, record[field])
        return total

    def tenant_records(self) -> None:
        by_tenant: dict[str, list[dict]] = {}
        for record in self.assets:
            by_tenant.setdefault(record["tenant_id"], []).append(record)
        for tenant, name, plan, _, _, utilisation in TENANTS:
            records = by_tenant.get(tenant, [])
            truth = sum(self.truth(r) for r in records)
            nightly = sum(r.get("size_bytes", 0) + (r.get("rendition_bytes", 0) if r["state"] == "ready" else 0)
                          for r in records if "size_bytes" in r)
            if utilisation is None:      # t-cascade: nearly full once its stuck interviews are done
                stuck_done = sum(len(render_waveform(self._source(r), r["asset_id"], r.get("duration_ms")))
                                 for r in records if r["asset_id"] in self.facts["stuck"])
                quota = truth + stuck_done + CASCADE_HEADROOM
                self.facts["usage"]["t-cascade_after_stuck"] = truth + stuck_done
            else:
                quota = -(-int(truth / utilisation) // (1 << 20)) * (1 << 20)
            created = T0 - (760 if tenant in FIRST_RELEASE else self.rng.randrange(120, 500)) * DAY
            item = {"tenant_id": tenant, "name": name, "plan": plan, "quota_bytes": quota, "used_bytes": nightly,
                    "usage_reported_at": T0 - 7 * 3600, "created_at": created}
            if tenant in CONTRACTS:
                signed, clauses = CONTRACTS[tenant]
                item["contract"] = {"signed": signed, "clauses": clauses}
            if tenant == "t-cirrus":
                item["kms_alias"] = CIRRUS_ALIAS
            if tenant in WATERMARKED:
                item["watermark"] = {"bucket": LEGACY, "key": f"watermarks/{tenant}-2024.png"}
            self.tenants.append(item)
            self.facts["usage"][tenant] = {"truth_at_release": truth, "quota_bytes": quota, "nightly": nightly}

    def _source(self, record: dict) -> bytes:
        version = self.objects[(INGEST, record["original_key"])][-1]
        return bytes(self.blobs[version["offset"]:version["offset"] + min(version["length"], 4096)])

    def ops(self) -> list[dict]:
        rows = []
        for number, name, description, when in OPS:
            rows.append({"number": number, "name": f"{number}_{name}", "description": description,
                         "applied_at": iso_epoch(when), "seconds": round(self.rng.uniform(2, 400), 1),
                         "summary": "{}"})
        return rows

    def queues(self) -> list[dict]:
        messages = []
        for key in self.facts["legacy_keys"][:12]:
            record = {"eventVersion": "2.1", "eventSource": "aws:s3", "awsRegion": REGION,
                      "eventTime": "2024-12-18T03:12:44.000Z", "eventName": "ObjectCreated:Put",
                      "s3": {"bucket": {"name": LEGACY, "arn": f"arn:aws:s3:::{LEGACY}"},
                             "object": {"key": key, "size": self.object_size(LEGACY, key)}}}
            messages.append(json.dumps({"Records": [record]}, separators=(",", ":")))
        return [{"name": "legacy-thumbs-events", "attributes": {"MessageRetentionPeriod": "1209600"}, "messages": messages}]


def write_out(world: World, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    rows = {"assets": world.assets, "tenants": world.tenants, "ops_applied": world.ops()}
    for table, items in rows.items():
        with (out / f"{table}.ndjson").open("w") as handle:
            for item in items:
                handle.write(json.dumps(item, separators=(",", ":"), sort_keys=True) + "\n")
    (out / "tables.json").write_text(json.dumps(TABLES, indent=1, sort_keys=True))
    (out / "blobs.bin").write_bytes(bytes(world.blobs))
    with (out / "objects.ndjson").open("w") as handle:
        for (bucket, key), versions in sorted(world.objects.items()):
            handle.write(json.dumps({"bucket": bucket, "key": key, "versions": versions}, separators=(",", ":"),
                                    sort_keys=True) + "\n")
    resources = {
        "keys": [{"alias": alias, "id": key_id} for alias, key_id in sorted(KEYS.items())],
        "buckets": [{"name": INGEST, "versioned": True, "kms": CONTENT_ALIAS},
                    {"name": RENDITIONS, "versioned": True}, {"name": LEGACY, "versioned": True}],
        "markers": [{"bucket": b, "key": k} for b, k in world.markers],
        "queues": world.queues(),
    }
    (out / "resources.json").write_text(json.dumps(resources, indent=1, sort_keys=True))
    counts = {"assets": len(world.assets), "tenants": len(world.tenants), "objects": len(world.objects),
              "object_versions": sum(len(v) for v in world.objects.values()), "markers": len(world.markers),
              "blob_bytes": len(world.blobs)}
    (out / "counts.json").write_text(json.dumps(counts, indent=1, sort_keys=True))
    return counts


def facts(world: World) -> dict:
    data = dict(world.facts)
    data["tenants"] = {t["tenant_id"]: t for t in world.tenants}
    data["keys"] = KEYS
    data["stuck_ids"] = sorted(world.facts["stuck"])
    data["first_release_ids"] = sorted(world.facts["first_release"])
    data["production_time"] = T0
    return data


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=20260302)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--facts", type=Path)
    args = parser.parse_args(argv)
    world = World(args.seed)
    world.build()
    if args.out:
        print(json.dumps(write_out(world, args.out), sort_keys=True))
    if args.facts:
        args.facts.write_text(json.dumps(facts(world), sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
