"""Verify relaybox webhook signatures (docs/signing.md of the relaybox repository).

    from relaysig import verify, SignatureError

    try:
        verify(headers, body, secrets=[secret])
    except SignatureError as e:
        return 401, str(e)

A request carries ``X-Relay-Signature: t=<unix seconds>,v1=<hex>[,v1=<hex>...]``. Each ``v1`` is the
hex HMAC-SHA256, under one of the endpoint's secrets, of canonical string v1::

    v1\\n<X-Relay-Delivery>\\n<t>\\n<signed header lines>\\n\\n<hex sha256 of the body>

The signed header lines are ``<lower-cased name>:<trimmed value>``, one for each name listed in
``X-Relay-Signed-Headers`` (comma-separated), sorted and joined with ``\\n``; none when it is absent.
A request passes when any ``v1`` matches any of the secrets (there are two during a secret
rotation) and ``t`` is within ``TOLERANCE`` seconds of the receiver's clock.

The package uses the standard library only.
"""

from relaysig.verify import (
    TOLERANCE,
    SignatureError,
    NoSignature,
    Malformed,
    Expired,
    Mismatch,
    canonical,
    signed_header_lines,
    parse_signature,
    reserved,
    sign,
    verify,
    Verifier,
)

__all__ = [
    "TOLERANCE",
    "SignatureError",
    "NoSignature",
    "Malformed",
    "Expired",
    "Mismatch",
    "canonical",
    "signed_header_lines",
    "parse_signature",
    "reserved",
    "sign",
    "verify",
    "Verifier",
]

__version__ = "1.4.0"
