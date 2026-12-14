"""Signature verification for relaybox webhooks: canonical string v1."""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Iterable, Mapping, Sequence

#: How far ``t`` may be from the receiver's clock, in seconds.
TOLERANCE = 300

#: Header names of a signed request.
HEADER_SIGNATURE = "x-relay-signature"
HEADER_SIGNED_HEADERS = "x-relay-signed-headers"
HEADER_DELIVERY = "x-relay-delivery"

_RESERVED = frozenset({"host", "content-type", "content-length", "user-agent"})


class SignatureError(Exception):
    """A request's signature does not verify."""


class NoSignature(SignatureError):
    """The request has no X-Relay-Signature."""


class Malformed(SignatureError):
    """The signature header, or a header it relies on, is malformed or missing."""


class Expired(SignatureError):
    """The signature's timestamp is outside the tolerance."""


class Mismatch(SignatureError):
    """No signature matches any of the secrets."""


def _lower_headers(headers: Mapping[str, str] | Iterable[tuple[str, str]]) -> dict[str, list[str]]:
    """Headers by lower-cased name, every value kept (a name may repeat)."""
    items = headers.items() if isinstance(headers, Mapping) else headers
    out: dict[str, list[str]] = {}
    for name, value in items:
        if isinstance(value, (list, tuple)):
            out.setdefault(name.lower(), []).extend(str(v) for v in value)
        else:
            out.setdefault(name.lower(), []).append(str(value))
    return out


def reserved(name: str) -> bool:
    """Whether a header name is reserved by the signing spec (it cannot be a custom header)."""
    name = name.strip().lower()
    return name in _RESERVED or name.startswith("x-relay-")


def canonical(delivery_id: str, t: int, header_lines: Sequence[str], body: bytes) -> str:
    """Canonical string v1 of a request."""
    digest = hashlib.sha256(body).hexdigest()
    return "v1\n%s\n%d\n%s\n\n%s" % (delivery_id, t, "\n".join(header_lines), digest)


def sign(secret: str, canonical_string: str) -> str:
    """The hex HMAC-SHA256 of a canonical string under one secret (what relaybox sends)."""
    return hmac.new(secret.encode(), canonical_string.encode(), hashlib.sha256).hexdigest()


def signed_header_lines(headers: Mapping[str, str] | Iterable[tuple[str, str]]) -> list[str]:
    """The lines of the headers X-Relay-Signed-Headers lists, sorted."""
    by_name = _lower_headers(headers)
    listed = ",".join(by_name.get(HEADER_SIGNED_HEADERS, []))
    if not listed.strip():
        return []
    lines = []
    for name in listed.split(","):
        name = name.strip().lower()
        if not name:
            continue
        values = by_name.get(name)
        if not values:
            raise Malformed("signed header %s is missing" % name)
        lines.append("%s:%s" % (name, ",".join(values).strip()))
    lines.sort()
    return lines


def parse_signature(value: str) -> tuple[int, list[str]]:
    """``t`` and the ``v1`` values of an X-Relay-Signature header."""
    t = None
    signatures = []
    for part in value.split(","):
        key, sep, val = part.strip().partition("=")
        if not sep:
            raise Malformed("signature part %r is not key=value" % part.strip())
        if key == "t":
            if t is not None:
                raise Malformed("two timestamps")
            try:
                t = int(val)
            except ValueError:
                raise Malformed("timestamp %r is not a number" % val) from None
        elif key == "v1":
            signatures.append(val)
        # Other versions are ignored: a receiver verifies the ones it knows.
    if t is None:
        raise Malformed("no timestamp")
    if not signatures:
        raise Malformed("no v1 signature")
    return t, signatures


def verify(
    headers: Mapping[str, str] | Iterable[tuple[str, str]],
    body: bytes,
    secrets: Sequence[str],
    now: float | None = None,
    tolerance: int = TOLERANCE,
) -> None:
    """Verify a request; raise a :class:`SignatureError` when it does not pass.

    ``headers`` may be a mapping (any case) or a list of (name, value) pairs; ``body`` is the body
    exactly as received. ``secrets`` are the endpoint's current secrets (two during a rotation).
    """
    if not secrets:
        raise ValueError("no secrets to verify with")
    by_name = _lower_headers(headers)
    values = by_name.get(HEADER_SIGNATURE)
    if not values or not values[0]:
        raise NoSignature("no X-Relay-Signature")
    t, signatures = parse_signature(values[0])
    now = time.time() if now is None else now
    if abs(now - t) > tolerance:
        raise Expired("timestamp %d is %ds from now" % (t, int(now - t)))
    delivery = (by_name.get(HEADER_DELIVERY) or [""])[0]
    if not delivery:
        raise Malformed("no X-Relay-Delivery")
    string = canonical(delivery, t, signed_header_lines(headers), body)
    for secret in secrets:
        want = sign(secret, string)
        for got in signatures:
            if hmac.compare_digest(got.lower(), want):
                return
    raise Mismatch("no signature matches")


class Verifier:
    """A verifier for one endpoint: its secrets, and the clock and tolerance to use.

    During a secret rotation, hold both secrets until relaybox stops signing with the old one.
    """

    def __init__(self, secrets: Sequence[str], tolerance: int = TOLERANCE, clock=time.time):
        if not secrets:
            raise ValueError("no secrets")
        self.secrets = list(secrets)
        self.tolerance = tolerance
        self.clock = clock

    def verify(self, headers, body: bytes) -> None:
        verify(headers, body, self.secrets, now=self.clock(), tolerance=self.tolerance)

    def is_valid(self, headers, body: bytes) -> bool:
        try:
            self.verify(headers, body)
        except SignatureError:
            return False
        return True
