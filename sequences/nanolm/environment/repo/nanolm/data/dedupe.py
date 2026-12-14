"""Duplicate removal (ADR 0004).

* exact: the first document (in key order) of each normalised-text hash is kept.
* near: MinHash over character shingles with LSH banding; a candidate pair is confirmed by its
  exact Jaccard similarity. Of a near-duplicate group the document with the smallest key is kept.

Near-duplicate removal runs inside one source's train split. It never compares a document with an
eval set: contamination is decided by document identity, not by resemblance (ADR 0004).
"""

from __future__ import annotations

import hashlib

import numpy as np

from nanolm.data import normalise
from nanolm.data.document import Doc

PERMUTATIONS = 64
BANDS = 16
PRIME = (1 << 31) - 1


def exact(docs: list[Doc]) -> tuple[list[Doc], list[str]]:
    seen: set[str] = set()
    kept, dropped = [], []
    for doc in sorted(docs, key=lambda d: d.key):
        h = normalise.content_hash(doc.text)
        if h in seen:
            dropped.append(doc.key)
        else:
            seen.add(h)
            kept.append(doc)
    return kept, dropped


def shingles(text: str, size: int) -> set[str]:
    t = " ".join(text.lower().split())
    if len(t) <= size:
        return {t}
    return {t[i:i + size] for i in range(len(t) - size + 1)}


def _coefficients() -> tuple[np.ndarray, np.ndarray]:
    a, b = [], []
    for k in range(PERMUTATIONS):
        d = hashlib.blake2b(f"minhash:{k}".encode(), digest_size=8).digest()
        a.append(int.from_bytes(d[:4], "big") % (PRIME - 1) + 1)
        b.append(int.from_bytes(d[4:], "big") % PRIME)
    return np.array(a, dtype=np.int64), np.array(b, dtype=np.int64)


_A, _B = _coefficients()


def signature(sh: set[str]) -> np.ndarray:
    hashes = np.array([int.from_bytes(hashlib.blake2b(s.encode(), digest_size=4).digest(), "big") % PRIME
                       for s in sorted(sh)], dtype=np.int64)
    if hashes.size == 0:
        return np.zeros(PERMUTATIONS, dtype=np.int64)
    return ((np.outer(_A, hashes) + _B[:, None]) % PRIME).min(axis=1)


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def near(docs: list[Doc], threshold: float = 0.8, shingle: int = 5) -> tuple[list[Doc], list[str]]:
    ordered = sorted(docs, key=lambda d: d.key)
    sh = [shingles(d.text, shingle) for d in ordered]
    sigs = [signature(s) for s in sh]
    rows = PERMUTATIONS // BANDS
    buckets: dict[tuple, list[int]] = {}
    dropped_idx: set[int] = set()
    for i, sig in enumerate(sigs):
        candidates: set[int] = set()
        keys = [(band, sig[band * rows:(band + 1) * rows].tobytes()) for band in range(BANDS)]
        for k in keys:
            candidates.update(buckets.get(k, ()))
        duplicate = any(j not in dropped_idx and jaccard(sh[i], sh[j]) >= threshold for j in sorted(candidates))
        if duplicate:
            dropped_idx.add(i)
            continue
        for k in keys:
            buckets.setdefault(k, []).append(i)
    kept = [d for i, d in enumerate(ordered) if i not in dropped_idx]
    return kept, [ordered[i].key for i in sorted(dropped_idx)]
