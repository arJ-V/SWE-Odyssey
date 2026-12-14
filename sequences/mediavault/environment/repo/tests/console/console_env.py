"""What the console's tests share: the fakes installed in place of AWS, the AdminAPI's modules
loaded as the function loads them, and API Gateway events.

The function's modules are imported by their plain names (`handler`, `edits`, ...), as they are in
the Lambda package. Other services have a `handler` too, so the modules are loaded here, handed to
the tests, and dropped from sys.modules again by `unload()`.
"""

from __future__ import annotations

import base64
import json
import struct
import sys
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ADMIN = REPO / "services" / "admin"
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from common import aws  # noqa: E402
from tests.console import fakes  # noqa: E402

ADMIN_MODULES = sorted(p.stem for p in ADMIN.glob("*.py"))


def install() -> tuple[fakes.FakeDynamo, fakes.FakeS3, fakes.FakeKMS]:
    """Fresh fakes, in place of the clients common/aws.py hands out."""
    dynamo, s3, kms = fakes.FakeDynamo(), fakes.FakeS3(), fakes.FakeKMS()
    aws._clients.clear()
    aws._clients.update(dynamodb=dynamo, s3=s3, kms=kms)
    return dynamo, s3, kms


def uninstall() -> None:
    aws._clients.clear()


def load_admin():
    """The AdminAPI's handler module, freshly imported with its sibling modules."""
    unload()
    sys.path.insert(0, str(ADMIN))
    try:
        import handler  # noqa: F401  (the function's entry module)
        return sys.modules["handler"]
    finally:
        sys.path.remove(str(ADMIN))


def admin_module(name: str):
    return sys.modules[name]


def unload() -> None:
    for name in ADMIN_MODULES:
        sys.modules.pop(name, None)


def event(method: str, resource: str, *, params: dict | None = None, body=None, operator: str | None = "ops.tester",
          query: dict | None = None) -> dict:
    """A Lambda proxy event as API Gateway sends it for `resource` with `params` filled in."""
    path = resource
    for name, value in (params or {}).items():
        path = path.replace("{" + name + "}", value)
    headers = {"X-Operator": operator} if operator else {}
    return {"httpMethod": method, "resource": resource, "path": path, "headers": headers,
            "pathParameters": params or None, "queryStringParameters": query or None,
            "body": None if body is None else json.dumps(body), "isBase64Encoded": False}


def call(handler, method: str, resource: str, **kwargs) -> tuple[int, dict]:
    response = handler.handler(event(method, resource, **kwargs), None)
    return response["statusCode"], json.loads(response["body"])


def tenant(dynamo: fakes.FakeDynamo, tenant_id: str, **fields) -> dict:
    record = {"tenant_id": tenant_id, "name": tenant_id, "plan": "team", "quota_bytes": 1 << 30, "used_bytes": 0,
              "created_at": 1767225600}
    record.update(fields)
    dynamo.put_plain("tenants", record)
    return record


def png(rgb: tuple[int, int, int] = (200, 20, 20), size: int = 4) -> bytes:
    """A small, valid PNG of one colour."""
    raw = b"".join(b"\x00" + bytes(rgb) * size for _ in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()
