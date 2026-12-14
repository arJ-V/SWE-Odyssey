"""The train/eval split (ADR 0004): ``blake2b(salt, key) mod 1000 < eval_permille`` is eval.

Decided by the document key alone, so a document stays on its side in every rebuild.
"""

from __future__ import annotations

import hashlib


def bucket(salt: str, key: str) -> int:
    digest = hashlib.blake2b(f"{salt}\x00{key}".encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big") % 1000


def in_eval(salt: str, key: str, eval_permille: int) -> bool:
    return bucket(salt, key) < eval_permille
