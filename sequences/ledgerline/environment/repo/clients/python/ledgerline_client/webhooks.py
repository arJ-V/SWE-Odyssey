"""Verifying webhooks from ledgerline (docs/api-webhooks.md, "Signatures").

    event = webhooks.verify(request_body, request.headers["Ledgerline-Signature"], secret)

verify() returns the parsed event only when the body, exactly as received (bytes), was signed with
one of your secrets within `tolerance` seconds; otherwise it raises SignatureError (answer 400).
The header is `t=<unix seconds>,v1=<hex>[,v1=<hex>]`, each v1 the HMAC-SHA256 of `<t>.<body>` under
one secret (two during a rotation). Deliveries are at least once: keep the event ids you handled.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time

__all__ = ["HEADER", "SignatureError", "construct_event", "parse_header", "sign", "signature_header", "verify"]

HEADER = "Ledgerline-Signature"
SCHEME = "v1"
DEFAULT_TOLERANCE = 300


class SignatureError(ValueError):
    """The delivery is not authentic, or not recent enough to be trusted. `reason` says which:
    `malformed_header`, `no_signature`, `timestamp_outside_tolerance`, `mismatch`, `invalid_body`."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


def _bytes(payload) -> bytes:
    if isinstance(payload, bytes):
        return payload
    if isinstance(payload, bytearray):
        return bytes(payload)
    if isinstance(payload, str):
        return payload.encode()
    raise TypeError("pass the body as received: bytes (or str)")


def parse_header(header: str) -> tuple[int, list[str]]:
    """(timestamp, [v1 signatures]) from a signature header; SignatureError when it cannot be read."""
    if not header or not isinstance(header, str):
        raise SignatureError("malformed_header", f"no {HEADER} header")
    timestamp, signatures = None, []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t":
            try:
                timestamp = int(value)
            except ValueError:
                raise SignatureError("malformed_header", "the timestamp is not a number") from None
        elif key == SCHEME and value:
            signatures.append(value.strip())
    if timestamp is None:
        raise SignatureError("malformed_header", "the header has no timestamp")
    if not signatures:
        raise SignatureError("no_signature", f"the header has no {SCHEME} signature")
    return timestamp, signatures


def sign(payload, secret: str, timestamp: int) -> str:
    """The v1 signature of a body (for tests of your own endpoint)."""
    message = f"{int(timestamp)}.".encode() + _bytes(payload)
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def signature_header(payload, secrets, timestamp: int | None = None) -> str:
    """A whole header as ledgerline sends it, signed with one secret or several."""
    secrets = [secrets] if isinstance(secrets, str) else list(secrets)
    stamp = int(time.time()) if timestamp is None else int(timestamp)
    return ",".join([f"t={stamp}"] + [f"{SCHEME}={sign(payload, secret, stamp)}" for secret in secrets])


def verify(payload, header: str, secrets, *, tolerance: int = DEFAULT_TOLERANCE, now: float | None = None) -> dict:
    """The event, when `header` signs `payload` with one of `secrets` within `tolerance` seconds."""
    body = _bytes(payload)
    timestamp, signatures = parse_header(header)
    secrets = [secrets] if isinstance(secrets, str) else list(secrets)
    if not secrets or not all(isinstance(secret, str) and secret for secret in secrets):
        raise ValueError("pass your endpoint's secret (whsec_...), or a list of them")
    current = time.time() if now is None else now
    if tolerance and abs(current - timestamp) > tolerance:
        raise SignatureError("timestamp_outside_tolerance",
                             f"signed at {timestamp}, {int(current - timestamp)} s from now (tolerance {tolerance} s)")
    expected = [sign(body, secret, timestamp) for secret in secrets]
    if not any(hmac.compare_digest(mine, theirs) for mine in expected for theirs in signatures):
        raise SignatureError("mismatch", "no signature matches the body under the secrets given")
    try:
        event = json.loads(body.decode())
    except (UnicodeDecodeError, ValueError):
        raise SignatureError("invalid_body", "the signed body is not JSON") from None
    if not isinstance(event, dict) or "id" not in event or "topic" not in event:
        raise SignatureError("invalid_body", "the signed body is not a webhook event")
    return event


def construct_event(payload, headers: dict, secrets, **options) -> dict:
    """verify() with the request's headers as a mapping (any capitalisation)."""
    found = {str(name).lower(): value for name, value in (headers or {}).items()}
    return verify(payload, found.get(HEADER.lower(), ""), secrets, **options)
