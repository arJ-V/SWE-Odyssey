"""The mixture sampler (ADR 0005, ADR 0008).

Each row of a pretraining batch draws its shard set from the mixture's weights with an integer draw
keyed by ``(seed, step)``; the set's reader then gives the row its next document. Weights become
integers in millionths, so the draw is exact on every host.
"""

from __future__ import annotations

from nanolm import runtime

SCALE = 1_000_000


def thresholds(spec: dict[str, float]) -> list[tuple[str, int]]:
    """Cumulative integer thresholds over the sets in name order, zero weights left out."""
    out, total = [], 0
    for name in sorted(spec):
        w = int(round(float(spec[name]) * SCALE))
        if w > 0:
            total += w
            out.append((name, total))
    return out


def choose(seed: int, step: int, spec: dict[str, float], batch: int) -> list[str]:
    """The shard set of each row of step ``step``."""
    table = thresholds(spec)
    if not table:
        raise ValueError("mixture has no set with a positive weight")
    total = table[-1][1]
    draws = runtime.rng(seed, step).integers(0, total, size=batch)
    out = []
    for d in draws:
        for name, upper in table:
            if d < upper:
                out.append(name)
                break
    return out
