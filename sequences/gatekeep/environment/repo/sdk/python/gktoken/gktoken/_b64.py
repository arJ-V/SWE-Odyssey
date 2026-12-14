"""base64url without padding, strictly: the only encoding in a gatekeep token (ADR 0002).

The standard library's decoder accepts padding, the standard alphabet and stray characters; the
gateway accepts none of them, so neither does this.
"""
from __future__ import annotations

import base64
import re

_ALPHABET = re.compile(r"\A[A-Za-z0-9_-]*\Z")


def encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def decode(text: str) -> bytes:
    """Decode unpadded base64url; ValueError on anything the gateway would refuse."""
    if not isinstance(text, str) or not _ALPHABET.match(text):
        raise ValueError("not base64url without padding")
    if len(text) % 4 == 1:
        raise ValueError("not a whole number of bytes")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
