"""Signing webhook deliveries (docs/api-webhooks.md, "Signatures").

Every attempt carries

    Ledgerline-Signature: t=<unix seconds>,v1=<hex>[,v1=<hex>]

where each v1 is the hex HMAC-SHA256, under one of the endpoint's secrets, of the timestamp, a dot
and the body exactly as sent (`f"{t}.".encode() + body`). While a rotated secret overlaps the new
one, both sign and the header carries two v1 values; a receiver accepts the delivery when any
of them matches a secret it knows. The timestamp is the attempt's, not the event's, so a retry
is signed afresh and a receiver can refuse old attempts (replays).

The merchant's side of this is clients/python/ledgerline_client/webhooks.py (verify()); the tests
in tests/sdk/ check that what this module signs, that one accepts.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets as _secrets

HEADER = "Ledgerline-Signature"
EVENT_HEADER = "Ledgerline-Event-Id"
TOPIC_HEADER = "Ledgerline-Topic"
DELIVERY_HEADER = "Ledgerline-Delivery"
SCHEME = "v1"
SECRET_PREFIX = "whsec_"


def new_secret() -> str:
    """A fresh endpoint secret: 32 random bytes, URL-safe, with a prefix that says what it is."""
    return SECRET_PREFIX + _secrets.token_urlsafe(32)


def signature(secret: str, timestamp: int, body: bytes) -> str:
    message = f"{int(timestamp)}.".encode() + body
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def header(secrets: list[str], timestamp: int, body: bytes) -> str:
    """The signature header for one attempt, signed with every secret given (newest first)."""
    if not secrets:
        raise ValueError("an endpoint without a secret cannot be sent to")
    parts = [f"t={int(timestamp)}"] + [f"{SCHEME}={signature(secret, timestamp, body)}" for secret in secrets]
    return ",".join(parts)


def headers(secrets: list[str], timestamp: int, body: bytes, *, event_id: str, topic: str, delivery_id: str,
            attempt: int, user_agent: str) -> dict[str, str]:
    """Every header of an attempt."""
    return {"Content-Type": "application/json", "User-Agent": user_agent, HEADER: header(secrets, timestamp, body),
            EVENT_HEADER: event_id, TOPIC_HEADER: topic, DELIVERY_HEADER: f"{delivery_id};attempt={attempt}"}


def hint(secret: str) -> str:
    """What may be shown of a secret: its prefix and last four characters."""
    if not secret:
        return ""
    return f"{SECRET_PREFIX}...{secret[-4:]}"


def body_digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()
