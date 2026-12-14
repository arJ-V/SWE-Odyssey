"""What the analysis tests share, on top of tests/indexer/: the fakes with the `analysis` table, an ingest
bucket that answers ranged reads, originals made with the real container header, and mv-analyze loaded
by its modules' plain names, as in its package (tests/indexer/indexer_env.py).
"""

from __future__ import annotations

import io
import json

from botocore.exceptions import ClientError

from common import aws, config, container
from tests.indexer import fakes, indexer_env

TENANT = "t-devsound"
OTHER = "t-devother"

fakes.TABLES.setdefault("analysis", {"key": ("tenant_id", "asset_id"), "indexes": {}})


class Originals:
    """The ingest bucket: get_object with a byte range, as S3 answers it; errors by key."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.refuse: dict[str, str] = {}
        self.reads: list[dict] = []

    def get_object(self, Bucket, Key, Range=None):
        self.reads.append({"Bucket": Bucket, "Key": Key, "Range": Range})
        if Bucket != config.INGEST_BUCKET or Key in self.refuse or Key not in self.objects:
            code = self.refuse.get(Key, "NoSuchKey")
            raise ClientError({"Error": {"Code": code, "Message": code}}, "GetObject")
        data = self.objects[Key]
        if Range is None:
            return {"Body": io.BytesIO(data), "ContentLength": len(data)}
        first, last = (int(n) for n in Range[len("bytes="):].split("-"))
        part = data[first:last + 1]
        return {"Body": io.BytesIO(part), "ContentLength": len(part),
                "ContentRange": f"bytes {first}-{first + len(part) - 1}/{len(data)}"}


def original(media: str, payload: bytes, duration_ms: int = 30000, frame=(1280, 720)) -> bytes:
    width, height = frame if media != "audio" else (0, 0)
    return container.header(media, duration_ms if media != "image" else 0, width, height) + payload


class Stack:
    def __init__(self):
        self.fake = indexer_env.install()
        self.dynamo = self.fake.dynamo
        self.s3 = Originals()
        aws._clients["s3"] = self.s3
        self.handler = indexer_env.load("analyze")
        import actions
        import analysis
        import loudness
        import routes
        import scenes
        import source
        self.actions, self.analysis, self.routes = actions, analysis, routes
        self.scenes, self.loudness, self.source = scenes, loudness, source
        self.tenant(TENANT)
        self.tenant(OTHER)

    def close(self):
        indexer_env.unload("analyze")
        indexer_env.uninstall()

    def tenant(self, tenant_id: str) -> None:
        self.dynamo.put_plain("tenants", {"tenant_id": tenant_id, "name": tenant_id, "plan": "team"})

    def asset(self, media: str = "video", payload: bytes = b"", *, tenant_id: str = TENANT, duration_ms: int = 30000,
              state: str = "ready", data: bytes | None = None, **extra) -> dict:
        record = indexer_env.asset(tenant_id, media=media, state=state, kinds=(), **extra)
        record["original_key"] = extra.get("original_key", f"in/{record['asset_id']}")
        if media != "image":
            record["duration_ms"] = duration_ms
        self.s3.objects[record["original_key"]] = data if data is not None else original(media, payload, duration_ms)
        self.dynamo.put_plain("assets", record)
        return record

    def call(self, method: str, asset_id: str, *, tenant: str | None = TENANT, body: dict | None = None):
        event = {"httpMethod": method, "resource": "/assets/{id}/analysis", "path": f"/assets/{asset_id}/analysis",
                 "headers": {"X-Tenant-Id": tenant} if tenant else {}, "pathParameters": {"id": asset_id},
                 "queryStringParameters": None, "body": json.dumps(body) if body is not None else None}
        response = self.handler.handler(event, None)
        return response["statusCode"], json.loads(response["body"])

    def act(self, action: str, **payload) -> dict:
        return self.handler.handler(dict(payload, action=action), None)

    def record(self, asset: dict) -> dict:
        return [r for r in self.dynamo.plain("assets") if r["asset_id"] == asset["asset_id"]][0]


def blocks(*parts: tuple[int, int]) -> bytes:
    """A payload of runs: (byte value, length) each; a run of one value is one steady 'picture'."""
    return b"".join(bytes([value]) * length for value, length in parts)


def spread(length: int, low: int = 0, high: int = 255) -> bytes:
    """Bytes cycling evenly through [low, high]: a picture with every brightness."""
    span = high - low + 1
    return bytes(low + (i * 7) % span for i in range(length))
