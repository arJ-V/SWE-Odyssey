"""Learning-rate schedule: linear warmup, then cosine decay to ``min_lr`` over the run's steps."""

from __future__ import annotations

import math


class LRSchedule:
    def __init__(self, lr: float, min_lr: float, warmup: int, total: int):
        self.base_lr, self.min_lr, self.warmup, self.total = float(lr), float(min_lr), int(warmup), int(total)
        self.t = 0

    def lr(self) -> float:
        t = self.t
        if t < self.warmup:
            return self.base_lr * (t + 1) / self.warmup
        if t >= self.total:
            return self.min_lr
        progress = (t - self.warmup) / max(1, self.total - self.warmup)
        return self.min_lr + 0.5 * (self.base_lr - self.min_lr) * (1 + math.cos(math.pi * progress))

    def step(self) -> None:
        self.t += 1

    def state_dict(self) -> dict:
        return {"t": self.t}

    def load_state_dict(self, state: dict) -> None:
        self.t = int(state["t"])
