"""Reading an asset's files the way its owner would: a link from the delivery API, then the link.

The export does not read the content buckets itself. Where a file is, which bucket and which key
hold it, whether the asset can be delivered at all and with which content type, is the delivery
API's to decide (services/deliver), for a download and for an export alike, so an export gets what
a download gets and needs no change when delivery does. The function's role therefore holds no grant
on the content buckets, only on invoking `mv-deliver`; the link carries the delivery function's
own access, as it does for a customer.

The bytes are counted and hashed as they are read (docs/adr/0004-content-identity.md: a file's
identity is the SHA-256 of its bytes, never a storage checksum).
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.request

from common import aws

ORIGIN = os.environ.get("EXPORT_ORIGIN_FUNCTION", "mv-deliver")
ROUTE = "/assets/{id}/renditions/{kind}"
CHUNK = 1024 * 1024
TIMEOUT = 60


class Unreadable(Exception):
    """A file the delivery API offered could not be read through its link."""


def ask(tenant_id: str, asset_id: str, kind: str) -> tuple[int, dict]:
    """(status, answer) of the delivery function for the owner's request for this file. Raises
    Unreadable when the function cannot be asked or does not answer like an API function."""
    event = {
        "resource": ROUTE, "httpMethod": "GET", "path": f"/assets/{asset_id}/renditions/{kind}",
        "pathParameters": {"id": asset_id, "kind": kind},
        "headers": {"X-Tenant-Id": tenant_id, "Via": "1.1 mv-export"},
        "queryStringParameters": None, "body": None, "isBase64Encoded": False,
        "requestContext": {"requestId": "export", "stage": "prod", "resourcePath": ROUTE},
    }
    response = aws.client("lambda").invoke(FunctionName=ORIGIN, Payload=json.dumps(event).encode())
    raw = response["Payload"].read() or b"null"
    if response.get("FunctionError"):
        raise Unreadable(f"{asset_id} {kind}: {ORIGIN} failed: {raw[:300]!r}")
    try:
        proxy = json.loads(raw)
        return int(proxy["statusCode"]), json.loads(proxy.get("body") or "{}")
    except (ValueError, KeyError, TypeError) as exc:
        raise Unreadable(f"{asset_id} {kind}: {ORIGIN} did not answer like an API function") from exc


def download(url: str, label: str) -> tuple[bytes, str]:
    """(bytes, SHA-256 hex) of the file behind a delivery link. Raises Unreadable with the HTTP
    status when the link does not serve it."""
    digest, chunks = hashlib.sha256(), []
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as response:  # noqa: S310 - a link delivery made
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                digest.update(chunk)
                chunks.append(chunk)
    except urllib.error.HTTPError as exc:
        raise Unreadable(f"{label}: the link answered HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise Unreadable(f"{label}: the link could not be read ({type(exc).__name__})") from None
    return b"".join(chunks), digest.hexdigest()
