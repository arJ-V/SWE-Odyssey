"""Process-wide determinism for every nanolm entry point (ADR 0008).

Call ``runtime.init(seed)`` first thing in anything that trains, evaluates, samples or builds data.
It pins torch to one thread and to deterministic algorithms, and gives back the seed so callers can
derive their own counter-keyed generators with :func:`rng`.

Samplers never share a stateful generator: each draw is keyed by ``(seed, step, ...)`` so a run that
stops and restarts at step ``k`` sees exactly the draws it would have seen.
"""

from __future__ import annotations

import hashlib
import os

import numpy as np

_THREAD_VARS = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")
_initialised: int | None = None


def init(seed: int = 0) -> int:
    """Pin threads and algorithms; idempotent. Returns ``seed``."""
    global _initialised
    for var in _THREAD_VARS:
        os.environ[var] = "1"
    import torch  # imported late: data-only tools never pay for torch

    if _initialised is None:
        torch.set_num_threads(1)
        try:
            torch.set_num_interop_threads(1)
        except RuntimeError:
            pass  # already set by an earlier caller in this process
        torch.use_deterministic_algorithms(True)
    torch.manual_seed(seed)
    _initialised = seed
    return seed


def rng(seed: int, *keys: int | str) -> np.random.Generator:
    """A fresh generator for one draw site, keyed by the seed and any integers or strings."""
    words = [int(seed) & 0xFFFFFFFF]
    for key in keys:
        if isinstance(key, str):
            words.append(int.from_bytes(hashlib.blake2b(key.encode(), digest_size=4).digest(), "little"))
        else:
            words.append(int(key) & 0xFFFFFFFF)
    return np.random.Generator(np.random.PCG64(words))


def stable_hash(*parts: str, size: int = 8) -> int:
    """blake2b over the parts joined by NUL, as an unsigned integer (split rules, orders)."""
    digest = hashlib.blake2b("\x00".join(parts).encode(), digest_size=size).digest()
    return int.from_bytes(digest, "big")
