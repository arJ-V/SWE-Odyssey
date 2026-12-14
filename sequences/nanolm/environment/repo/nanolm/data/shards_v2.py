"""Shard format v2 (ADR 0002), written since 2025-12 for every source but faq.

    b"NLS2"  u32 header length  header (JSON, UTF-8)  tokens (u16 little-endian)  [mask (u8 per token)]

The header lists the shard's documents in order: ``{"key", "n"}`` and, for dialogs, ``"turns":
[[role, n], ...]``. ``"mask": true`` means a label mask follows the tokens (1 = trained on).
"""

from __future__ import annotations

import json
import struct

import numpy as np

MAGIC = b"NLS2"


def write(docs: list[dict], tokenizer: str) -> bytes:
    """``docs``: dicts with key, tokens (sequence of ints), optional turns and mask."""
    has_mask = any(d.get("mask") is not None for d in docs)
    header_docs = []
    for d in docs:
        entry = {"key": d["key"], "n": len(d["tokens"])}
        if d.get("turns") is not None:
            entry["turns"] = [[role, int(n)] for role, n in d["turns"]]
        header_docs.append(entry)
    header = json.dumps({"tokenizer": tokenizer, "docs": header_docs, "mask": has_mask},
                        sort_keys=True, separators=(",", ":")).encode()
    tokens = np.concatenate([np.asarray(d["tokens"], dtype="<u2") for d in docs]) if docs else np.zeros(0, "<u2")
    parts = [MAGIC, struct.pack("<I", len(header)), header, tokens.tobytes()]
    if has_mask:
        parts.append(np.concatenate([np.asarray(d["mask"] if d.get("mask") is not None
                                                else np.ones(len(d["tokens"])), dtype="u1") for d in docs]).tobytes())
    return b"".join(parts)


def read(blob: bytes) -> list[dict]:
    if blob[:4] != MAGIC:
        raise ValueError("not a v2 shard")
    (hlen,) = struct.unpack("<I", blob[4:8])
    header = json.loads(blob[8:8 + hlen])
    total = sum(d["n"] for d in header["docs"])
    offset = 8 + hlen
    tokens = np.frombuffer(blob, dtype="<u2", count=total, offset=offset)
    mask = None
    if header.get("mask"):
        mask = np.frombuffer(blob, dtype="u1", count=total, offset=offset + 2 * total)
    out, pos = [], 0
    for d in header["docs"]:
        n = d["n"]
        doc = {"key": d["key"], "tokens": tokens[pos:pos + n].astype(np.int64)}
        if "turns" in d:
            doc["turns"] = [(role, int(k)) for role, k in d["turns"]]
        if mask is not None:
            doc["mask"] = mask[pos:pos + n].astype(np.int64)
        out.append(doc)
        pos += n
    return out


def header(blob: bytes) -> dict:
    (hlen,) = struct.unpack("<I", blob[4:8])
    return json.loads(blob[8:8 + hlen])
