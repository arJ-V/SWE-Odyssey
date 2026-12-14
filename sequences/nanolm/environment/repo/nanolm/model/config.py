"""Model configuration. One size is trained here; the numbers are recorded in every checkpoint."""

from __future__ import annotations

import dataclasses

from nanolm.tok import specials


@dataclasses.dataclass(frozen=True)
class GPTConfig:
    vocab_size: int = specials.padded_vocab(specials.BASE_VOCAB + 1)   # padded to a multiple of 64
    block_size: int = 128
    n_layer: int = 4
    n_head: int = 4
    d_model: int = 64

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "GPTConfig":
        return cls(**{k: d[k] for k in ("vocab_size", "block_size", "n_layer", "n_head", "d_model") if k in d})
