"""Checking a webhook delivery's signature, as a receiver should.

`MV-Signature: t=<unix seconds>,v1=<hex>[,v1=<hex>]`: HMAC-SHA256 of the timestamp, a full stop and the
raw body, keyed with the endpoint's secret. While a rotated secret is still valid there is one `v1` per
secret. A delivery is genuine when any `v1` matches (compared in constant time) and `t` is within five
minutes of the receiver's clock. docs/runbooks/webhooks.md, "A delivery", is the specification; the
signing side is services/webhooks/signing.py, and tests/sdk checks that the two agree.

    from mediavault.signatures import verify
    if not verify(secret, request.headers["MV-Signature"], request.body):
        return 400
"""

from __future__ import annotations

import hashlib
import hmac
import time

HEADER = "MV-Signature"
TOLERANCE_SEC = 300


def _parse(value: str) -> tuple[int | None, list[str]]:
    timestamp, found = None, []
    for part in (value or "").split(","):
        name, _, text = part.strip().partition("=")
        if name == "t" and text.isdigit():
            timestamp = int(text)
        elif name == "v1" and text:
            found.append(text)
    return timestamp, found


def expected(secret: str, timestamp: int, body: bytes) -> str:
    return hmac.new(secret.encode(), str(int(timestamp)).encode() + b"." + body, hashlib.sha256).hexdigest()


def verify(secret: str, header_value: str, body: bytes, *, now: float | None = None,
           tolerance: int = TOLERANCE_SEC) -> bool:
    """Whether `body`, delivered with this `MV-Signature` value, was signed with `secret` recently.
    Pass the body exactly as received (bytes), before any parsing."""
    if isinstance(body, str):
        raise TypeError("pass the raw body as bytes, exactly as it arrived")
    timestamp, signatures = _parse(header_value)
    now = time.time() if now is None else now
    if timestamp is None or not signatures or abs(now - timestamp) > tolerance:
        return False
    wanted = expected(secret, timestamp, body)
    return any(hmac.compare_digest(wanted, found) for found in signatures)
