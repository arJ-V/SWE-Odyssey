"""The value codec of the online store (ADR 0003). Part of the slot contract: whoever reads a slot
decodes it with this codec, so it does not change.

A stored value is one tag byte, then the payload:

    I  int64, 8 bytes big-endian          (dtype int; also the cutoff field _ts, epoch ms)
    F  float64, 8 bytes IEEE 754 big-endian (dtype float64)
    M  money: int64 minor units, as I     (dtype money)
    B  bool, one byte 0 or 1              (dtype bool)
    S  UTF-8 string                       (dtype string)
    N  explicit missing, no payload

Streaming counters are plain integers (HINCRBY), not codec values.
"""

from __future__ import annotations

import struct

TAGS = {"int": b"I", "float64": b"F", "money": b"M", "bool": b"B", "string": b"S"}
MISSING = b"N"


def tag_for(dtype: str) -> str | None:
    tag = TAGS.get(dtype)
    return tag.decode() if tag else None


def encode(value, dtype: str) -> bytes:
    if value is None:
        return MISSING
    tag = TAGS[dtype]
    if tag in (b"I", b"M"):
        return tag + struct.pack(">q", int(value))
    if tag == b"F":
        return tag + struct.pack(">d", float(value))
    if tag == b"B":
        return tag + (b"\x01" if value else b"\x00")
    return tag + str(value).encode("utf-8")


def encode_int(value: int) -> bytes:
    return b"I" + struct.pack(">q", int(value))


def decode(raw: bytes | None):
    """The value of a stored field; None when the field is absent or holds N."""
    if raw is None or raw == MISSING:
        return None
    tag, payload = raw[:1], raw[1:]
    if tag in (b"I", b"M"):
        return struct.unpack(">q", payload)[0]
    if tag == b"F":
        return struct.unpack(">d", payload)[0]
    if tag == b"B":
        return payload == b"\x01"
    if tag == b"S":
        return payload.decode("utf-8")
    raise ValueError(f"not a codec value: {raw[:16]!r}")
