"""Signing deliveries, and checking a signature as a receiver should.

`MV-Signature: t=<unix seconds>,v1=<hex>`: HMAC-SHA256, keyed with the endpoint's secret (its UTF-8
text), of the timestamp, a full stop and the body exactly as sent. While a rotated secret is still
valid the header carries one `v1=` per secret, the new one first. `verify()` is the receiver's check
(docs/runbooks/webhooks.md, "A delivery"): any `v1` matching in constant time, `t` within
TOLERANCE_SEC of the receiver's clock.
"""

from __future__ import annotations

import hashlib
import hmac

HEADER = "MV-Signature"
SCHEME = "v1"
TOLERANCE_SEC = 300


def digest(secret: str, timestamp: int, body: bytes) -> str:
    message = str(int(timestamp)).encode() + b"." + body
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def header(secrets: list[str], timestamp: int, body: bytes) -> str:
    """The header value for a body signed at `timestamp` with each secret, in order."""
    if not secrets:
        raise ValueError("no secret to sign with")
    return ",".join([f"t={int(timestamp)}"] + [f"{SCHEME}={digest(s, timestamp, body)}" for s in secrets])


def parse(value: str) -> tuple[int | None, list[str]]:
    timestamp, signatures = None, []
    for part in (value or "").split(","):
        name, _, found = part.strip().partition("=")
        if name == "t" and found.isdigit():
            timestamp = int(found)
        elif name == SCHEME and found:
            signatures.append(found)
    return timestamp, signatures


def verify(secret: str, value: str, body: bytes, now: int, tolerance: int = TOLERANCE_SEC) -> bool:
    """Whether a delivery with this header value and body was signed with `secret` recently enough."""
    timestamp, signatures = parse(value)
    if timestamp is None or not signatures or abs(now - timestamp) > tolerance:
        return False
    expected = digest(secret, timestamp, body)
    return any(hmac.compare_digest(expected, found) for found in signatures)
