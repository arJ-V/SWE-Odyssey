"""Sign requests the way relaybox does, for your receiver's own tests.

    from relaysig.testing import signed_headers
    headers = signed_headers(body, secret="whsec_test")
    response = client.post("/hooks", data=body, headers=headers)
"""

from __future__ import annotations

import time
import uuid
from typing import Iterable, Mapping

from relaysig.verify import canonical, sign


def signed_headers(
    body: bytes,
    secret: str | Iterable[str],
    delivery_id: str | None = None,
    t: int | None = None,
    signed: Mapping[str, str] | None = None,
    event_type: str = "test.event",
    attempt: int = 1,
) -> dict[str, str]:
    """The headers of a signed request: relaybox's, the signed custom headers given, and the signature
    (one ``v1`` per secret)."""
    secrets = [secret] if isinstance(secret, str) else list(secret)
    if not secrets:
        raise ValueError("at least one secret")
    delivery_id = delivery_id or "dlv_test_" + uuid.uuid4().hex[:16]
    t = int(time.time()) if t is None else t
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "relaybox-webhooks/1.0",
        "X-Relay-Delivery": delivery_id,
        "X-Relay-Event": "evt_test_" + uuid.uuid4().hex[:16],
        "X-Relay-Event-Type": event_type,
        "X-Relay-Attempt": str(attempt),
    }
    lines = []
    if signed:
        names = sorted(name.lower() for name in signed)
        headers["X-Relay-Signed-Headers"] = ",".join(names)
        for name, value in signed.items():
            headers[name] = value
            lines.append("%s:%s" % (name.lower(), value.strip()))
        lines.sort()
    string = canonical(delivery_id, t, lines, body)
    headers["X-Relay-Signature"] = "t=%d,%s" % (t, ",".join("v1=" + sign(s, string) for s in secrets))
    return headers
