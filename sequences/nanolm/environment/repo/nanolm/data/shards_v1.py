"""Shard format v1, the format of sets built before 2025-12 (and of the faq source's sets).

    b"NLS1"  u32 document count  then per document: u16 key length, key (UTF-8), u32 n, n x u16 tokens

No masks and no dialogs: v1 holds pretraining documents only.
"""

from __future__ import annotations

import struct

import numpy as np

MAGIC = b"NLS1"


def write(docs: list[dict], tokenizer: str) -> bytes:
    out = [MAGIC, struct.pack("<I", len(docs))]
    for d in docs:
        if d.get("turns") is not None or d.get("mask") is not None:
            raise ValueError("format v1 holds documents only (no dialogs, no masks)")
        key = d["key"].encode("utf-8")
        tokens = np.asarray(d["tokens"], dtype="<u2")
        out += [struct.pack("<H", len(key)), key, struct.pack("<I", len(tokens)), tokens.tobytes()]
    return b"".join(out)


def read(blob: bytes) -> list[dict]:
    if blob[:4] != MAGIC:
        raise ValueError("not a v1 shard")
    (count,) = struct.unpack_from("<I", blob, 4)
    pos, out = 8, []
    for _ in range(count):
        (klen,) = struct.unpack_from("<H", blob, pos)
        key = blob[pos + 2:pos + 2 + klen].decode("utf-8")
        pos += 2 + klen
        (n,) = struct.unpack_from("<I", blob, pos)
        pos += 4
        tokens = np.frombuffer(blob, dtype="<u2", count=n, offset=pos).astype(np.int64)
        pos += 2 * n
        out.append({"key": key, "tokens": tokens})
    return out
