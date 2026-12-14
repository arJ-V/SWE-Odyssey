"""What the portal's tests share: the fake catalog installed in place of AWS, the PortalAPI's modules
loaded as the function loads them, profiles that a test may change, events, and records.

The function's modules are imported by their plain names (`handler`, `files`, ...), as they are in
the Lambda package. Other services have a `handler` too, so `load()` imports them fresh and
`unload()` drops them from sys.modules again.

Records are made by `asset()` in the shape the pipeline writes them (docs/data-model.md): the
catalog field of each rendition kind given, its size in `rendition_sizes`. Tests that need a kind
the repository does not have add a profile for it with `Profiles.add()`; nothing here lists kinds.
"""

from __future__ import annotations

import itertools
import json
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PORTAL = REPO / "services" / "portal"
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from common import aws, profiles  # noqa: E402
from tests.portal import fakes  # noqa: E402

PORTAL_MODULES = sorted(p.stem for p in PORTAL.glob("*.py"))
TENANT = "t-devportal"
OTHER = "t-devother"
# 2026-05-01T00:00:00Z, and a day.
EPOCH = 1777593600
DAY = 86400


def install() -> fakes.FakeDynamo:
    dynamo = fakes.FakeDynamo()
    aws._clients.clear()
    aws._clients.update(dynamodb=dynamo)
    return dynamo


def uninstall() -> None:
    aws._clients.clear()


def load():
    """The PortalAPI's handler module, freshly imported with its sibling modules."""
    unload()
    sys.path.insert(0, str(PORTAL))
    try:
        import handler  # noqa: F401  (the function's entry module)
        return sys.modules["handler"]
    finally:
        sys.path.remove(str(PORTAL))


def module(name: str):
    return sys.modules[name]


def unload() -> None:
    for name in PORTAL_MODULES:
        sys.modules.pop(name, None)


class Profiles:
    """A copy of profiles/ that a test may add to, remove from and retire kinds in; the portal
    reads it in place of the repository's while the test runs."""

    def __init__(self):
        self.directory = Path(tempfile.mkdtemp(prefix="portal-profiles-"))
        for path in profiles.DIRECTORY.glob("*.yaml"):
            shutil.copy(path, self.directory / path.name)
        self._previous = profiles.DIRECTORY
        profiles.DIRECTORY = self.directory

    def kinds(self) -> list[str]:
        return sorted(profiles.load_all(self.directory))

    def profile(self, kind: str) -> dict:
        return profiles.load_all(self.directory)[kind]

    def add(self, kind: str, *, applies_to=("video",), content_type="application/octet-stream",
            filename: str | None = None) -> dict:
        text = "\n".join([f"# {kind}: a kind for a test.", f"kind: {kind}", f"handler: render_{kind}",
                          f"catalog_field: {kind}_key", f"content_type: {content_type}", "retention: standard",
                          f"applies_to: [{', '.join(applies_to)}]", f"filename: {filename or kind + '.bin'}", ""])
        (self.directory / f"{kind}.yaml").write_text(text)
        return self.profile(kind)

    def remove(self, kind: str) -> None:
        (self.directory / f"{kind}.yaml").unlink()

    def retired(self) -> list[str]:
        path = self.directory / "retired.yaml"
        listed = (profiles.parse(path.read_text()).get("retired") or []) if path.is_file() else []
        return sorted(listed if isinstance(listed, list) else [listed])

    def retire(self, *kinds: str, keep_profile: bool = False) -> None:
        """List `kinds` as retired, beside any already listed, and (unless `keep_profile`) remove
        their profiles."""
        for kind in kinds:
            path = self.directory / f"{kind}.yaml"
            if path.exists() and not keep_profile:
                path.unlink()
        listed = sorted(set(self.retired()) | set(kinds))
        (self.directory / "retired.yaml").write_text(f"retired: [{', '.join(listed)}]\n")

    def close(self) -> None:
        profiles.DIRECTORY = self._previous
        shutil.rmtree(self.directory, ignore_errors=True)


def event(method: str, resource: str, *, params: dict | None = None, tenant: str | None = TENANT,
          query: dict | None = None, body=None) -> dict:
    """A Lambda proxy event as API Gateway sends it. `query` values may be lists (repeated names)."""
    path = resource
    for name, value in (params or {}).items():
        path = path.replace("{" + name + "}", value)
    multi = {name: (value if isinstance(value, list) else [value]) for name, value in (query or {}).items()}
    single = {name: values[-1] for name, values in multi.items()}
    return {"httpMethod": method, "resource": resource, "path": path,
            "headers": {"X-Tenant-Id": tenant} if tenant else {},
            "pathParameters": params or None, "queryStringParameters": single or None,
            "multiValueQueryStringParameters": multi or None,
            "body": None if body is None else (body if isinstance(body, str) else json.dumps(body)),
            "isBase64Encoded": False}


class Context:
    aws_request_id = "req-test-0001"


def call(handler, method: str, resource: str, **kwargs) -> tuple[int, dict]:
    response = handler.handler(event(method, resource, **kwargs), Context())
    return response["statusCode"], json.loads(response["body"])


def raw(handler, method: str, resource: str, **kwargs) -> dict:
    return handler.handler(event(method, resource, **kwargs), Context())


def get(handler, path: str, **kwargs) -> tuple[int, dict]:
    """GET a concrete path (`/assets/ast-1/renditions/preview`), matched to its route template."""
    resource, params = match(handler, "GET", path)
    return call(handler, "GET", resource, params=params, **kwargs)


def match(handler, method: str, path: str) -> tuple[str, dict]:
    """The route template of `handler.ROUTES` that a concrete path takes, static parts first, as API
    Gateway resolves it, and the path parameters."""
    parts = [p for p in path.split("/") if p]
    best = None
    for (route_method, template) in handler.ROUTES:
        if route_method != method:
            continue
        pattern = [p for p in template.split("/") if p]
        if len(pattern) != len(parts):
            continue
        params, statics = {}, 0
        for want, have in zip(pattern, parts):
            if want.startswith("{"):
                params[want[1:-1]] = have
            elif want == have:
                statics += 1
            else:
                break
        else:
            if best is None or statics > best[0]:
                best = (statics, template, params)
    if best is None:
        raise AssertionError(f"no route for {method} {path}")
    return best[1], best[2]


def tenant(dynamo: fakes.FakeDynamo, tenant_id: str = TENANT, **fields) -> dict:
    record = {"tenant_id": tenant_id, "name": "Portal test tenant", "plan": "team", "quota_bytes": 1 << 30,
              "used_bytes": 0, "created_at": EPOCH - 30 * DAY}
    record.update(fields)
    dynamo.put_plain("tenants", record)
    return record


_ids = itertools.count(1)


def asset(dynamo: fakes.FakeDynamo, tenant_id: str = TENANT, *, state: str = "ready", media: str = "video",
          name: str | None = None, created: int | None = None, updated: int | None = None,
          size: int | None = 20_000, renditions: dict[str, int] | None = None, asset_id: str | None = None,
          **fields) -> dict:
    """An asset record as the pipeline leaves it. `renditions` is kind -> size; each kind's key is
    put in its profile's catalog field. Keys are placeholders: the portal never reads a key, only
    whether the record has one (and a test whose assertions do not depend on the key grammar keeps
    passing when the grammar changes)."""
    number = next(_ids)
    asset_id = asset_id or f"ast-{number:020x}"
    created = EPOCH + number * 60 if created is None else created
    record = {"tenant_id": tenant_id, "asset_id": asset_id, "state": state, "version": 3,
              "original_name": name or f"clip-{number}.mov", "original_key": f"(original of {asset_id})",
              "content_type": {"video": "video/quicktime", "image": "image/png", "audio": "audio/mpeg"}[media],
              "media_type": media, "created_at": created, "updated_at": updated if updated is not None else created + 5,
              "rendition_sizes": {}, "metadata": {"title": f"Asset {number}"}}
    if size is not None:
        record["size_bytes"] = size
    if media in ("video", "audio"):
        record["duration_ms"] = 30_000
    for kind, kind_size in (renditions or {}).items():
        record[profiles.load_all()[kind]["catalog_field"]] = f"({kind} of {asset_id})"
        record["rendition_sizes"][kind] = kind_size
    record.update(fields)
    dynamo.put_plain("assets", record)
    return record


def standard_renditions(media: str) -> dict[str, int]:
    """A size for every kind in service that applies to `media`: what a finished run leaves."""
    return {kind: 1000 + 10 * i for i, (kind, profile) in enumerate(sorted(profiles.load_all().items()))
            if media in (profile.get("applies_to") or [])}
