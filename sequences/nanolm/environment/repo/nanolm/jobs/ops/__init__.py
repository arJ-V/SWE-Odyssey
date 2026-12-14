"""The house ops: what a ``kind: py`` job's steps may name (ADR 0009).

An op is a function ``op(ctx, **args) -> dict`` registered with :func:`op`. It runs inside the
job's transaction: every registry call made through nanolm.registry.db uses that transaction, so a
failed job leaves no rows behind (blobs it wrote stay, unreferenced, and the next GC finds them).
"""

from __future__ import annotations

import dataclasses
from typing import Callable

REGISTRY: dict[str, Callable] = {}


@dataclasses.dataclass
class JobContext:
    number: int
    label: str
    conn: object
    log: Callable[[str], None] = print


def op(fn: Callable) -> Callable:
    REGISTRY[fn.__name__] = fn
    return fn


from nanolm.jobs.ops import data_ops, eval_ops, govern_ops, tok_ops  # noqa: E402,F401  (registration)
