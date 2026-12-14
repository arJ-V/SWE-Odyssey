"""Readers: which document each shard set gives next (ADR 0006).

A set's documents are read in a fixed order derived from the run's seed and the document keys
(so the order does not depend on how the set's shards are laid out), from position 0, wrapping
around at the end. A run's reader positions are one integer per set: how many documents it has
taken from that set so far.
"""

from __future__ import annotations

from nanolm import runtime


class DocOrder:
    def __init__(self, seed: int, set_name: str, keys: list[str]):
        self.n = len(keys)
        self.order = sorted(range(self.n), key=lambda i: (runtime.stable_hash(str(seed), set_name, keys[i]), keys[i]))

    def index(self, position: int) -> int:
        return self.order[position % self.n]


class Positions(dict):
    """set name -> documents taken."""

    def take(self, set_name: str) -> int:
        p = self.get(set_name, 0)
        self[set_name] = p + 1
        return p

    def to_dict(self) -> dict[str, int]:
        return {k: int(v) for k, v in sorted(self.items())}
