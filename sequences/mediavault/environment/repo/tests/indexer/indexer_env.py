"""What the indexer's and the edge's tests share: the fakes installed in place of AWS, a function's
modules loaded as Lambda loads them, a copy of profiles/ a test may change, catalog records in the
shape the pipeline writes them, and stream events in the shape Lambda delivers them.

A function's modules are imported by their plain names (`handler`, `query`, ...), as they are in
its package. Other services have modules of the same names, so `load()` imports them fresh and
`unload()` drops them from sys.modules again.
"""

from __future__ import annotations

import itertools
import json
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from boto3.dynamodb.types import TypeSerializer  # noqa: E402

from common import aws, profiles  # noqa: E402
from tests.indexer import fakes  # noqa: E402

TENANT = "t-devindex"
OTHER = "t-devother"
# 2026-06-01T00:00:00Z, and a day.
EPOCH = 1780272000
DAY = 86400

_serialize = TypeSerializer().serialize
_ids = itertools.count(1)
_sequence = itertools.count(1000)


class Installed:
    def __init__(self):
        self.dynamo = fakes.FakeDynamo()
        self.lam = fakes.FakeLambda()
        self.s3 = fakes.FakeS3()


def install() -> Installed:
    fake = Installed()
    aws._clients.clear()
    aws._clients.update(dynamodb=fake.dynamo, s3=fake.s3)
    aws._clients["lambda"] = fake.lam
    return fake


def uninstall() -> None:
    aws._clients.clear()


def service_modules(service: str) -> list[str]:
    return sorted(p.stem for p in (REPO / "services" / service).glob("*.py"))


def load(service: str, module: str = "handler"):
    """A module of a service, freshly imported with its sibling modules."""
    unload(service)
    directory = str(REPO / "services" / service)
    sys.path.insert(0, directory)
    try:
        __import__(module)
        return sys.modules[module]
    finally:
        sys.path.remove(directory)


def unload(*services: str) -> None:
    for service in services or ("indexer", "edge", "deliver"):
        for name in service_modules(service):
            sys.modules.pop(name, None)


class Profiles:
    """A copy of profiles/ that a test may add to and remove from; code reads it in place of the
    repository's while the test runs."""

    def __init__(self):
        self.directory = Path(tempfile.mkdtemp(prefix="index-profiles-"))
        for path in profiles.DIRECTORY.glob("*.yaml"):
            shutil.copy(path, self.directory / path.name)
        self._previous = profiles.DIRECTORY
        profiles.DIRECTORY = self.directory

    def kinds(self) -> list[str]:
        return sorted(profiles.load_all())

    def field(self, kind: str) -> str:
        return profiles.load_all()[kind]["catalog_field"]

    def add(self, kind: str, applies_to=("video",), content_type: str = "application/octet-stream") -> str:
        field = f"{kind}_key"
        (self.directory / f"{kind}.yaml").write_text(
            f"handler: render_{kind}\ncatalog_field: {field}\ncontent_type: {content_type}\n"
            f"retention: standard\napplies_to: [{', '.join(applies_to)}]\nfilename: {kind}.bin\n")
        return field

    def remove(self, kind: str) -> None:
        (self.directory / f"{kind}.yaml").unlink()

    def close(self) -> None:
        profiles.DIRECTORY = self._previous
        shutil.rmtree(self.directory, ignore_errors=True)


def asset(tenant_id: str = TENANT, *, name: str = "clip.mov", media: str = "video", state: str = "ready",
          metadata: dict | None = None, kinds: tuple[str, ...] | None = None, created: int | None = None,
          asset_id: str | None = None, version: int = 5, **extra) -> dict:
    """A catalog record. `kinds` are given files at their catalog fields (default: every kind in
    service that applies to the media type, when the asset is ready or partial)."""
    number = next(_ids)
    asset_id = asset_id or f"ast-{number:020x}"
    created = created if created is not None else EPOCH + number
    record = {"tenant_id": tenant_id, "asset_id": asset_id, "state": state, "version": version,
              "original_name": name, "content_type": {"video": "video/mp4", "image": "image/jpeg",
                                                      "audio": "audio/mpeg"}[media],
              "media_type": media, "size_bytes": 20016, "created_at": created, "updated_at": created + 60,
              "original_key": f"orig/{asset_id}", "metadata": dict(metadata or {}), "rendition_sizes": {}}
    if kinds is None:
        kinds = tuple(k for k, p in profiles.load_all().items() if media in (p.get("applies_to") or [])) \
            if state in ("ready", "partial") else ()
    registry = profiles.load_all()
    for kind in kinds:
        record[registry[kind]["catalog_field"]] = f"file/{asset_id}/{kind}"
        record["rendition_sizes"][kind] = 1000
    record.update(extra)
    return record


def stream_event(*changes: tuple[str, dict | tuple[str, str]], table: str = "assets") -> dict:
    """A batch as the event source mapping delivers it from a KEYS_ONLY stream: (eventName, record
    or (tenant, asset)); only the record's keys travel."""
    records = []
    for name, subject in changes:
        if isinstance(subject, dict):
            keys = {"tenant_id": subject["tenant_id"], "asset_id": subject["asset_id"]}
        else:
            keys = {"tenant_id": subject[0], "asset_id": subject[1]}
        body = {"Keys": {k: _serialize(v) for k, v in keys.items()}, "SequenceNumber": str(next(_sequence)),
                "StreamViewType": "KEYS_ONLY", "SizeBytes": 100}
        records.append({"eventID": str(next(_sequence)), "eventName": name, "eventVersion": "1.1",
                        "eventSource": "aws:dynamodb", "awsRegion": "us-east-1", "dynamodb": body,
                        "eventSourceARN": f"arn:aws:dynamodb:us-east-1:000000000000:table/{table}/stream/2026-06-01T00:00:00.000"})
    return {"Records": records}


def request(method: str, resource: str, *, tenant: str | None = TENANT, params: dict | None = None,
            query: dict | None = None) -> dict:
    headers = {"X-Tenant-Id": tenant} if tenant else {}
    return {"httpMethod": method, "resource": resource, "path": resource, "headers": headers,
            "pathParameters": params, "queryStringParameters": query, "body": None}


def call(handler_module, method: str, resource: str, **kwargs) -> tuple[int, dict, dict]:
    response = handler_module.handler(request(method, resource, **kwargs), None)
    return response["statusCode"], json.loads(response["body"]), response.get("headers") or {}


def put_assets(fake: Installed, *records: dict) -> None:
    for record in records:
        fake.dynamo.put_plain("assets", record)
