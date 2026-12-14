"""Changing a model's vocabulary rows (ADR 0003).

A model has ``padded_vocab(n)`` embedding rows for a tokenizer of ``n`` ids, so a tokenizer that
adds special tokens inside the padding needs no new rows. Growing past the padding is
:func:`grow`; the new rows start as copies of ``<|endoftext|>``'s row.
"""

from __future__ import annotations

import torch

from nanolm.tok import specials


def grow(state: dict, n_vocab: int) -> dict:
    """A model state dict with at least ``padded_vocab(n_vocab)`` embedding rows."""
    rows = specials.padded_vocab(n_vocab)
    wte = state["wte.weight"]
    if wte.shape[0] >= rows:
        return state
    extra = wte[specials.id(specials.ENDOFTEXT)].unsqueeze(0).repeat(rows - wte.shape[0], 1)
    out = dict(state)
    out["wte.weight"] = torch.cat([wte, extra], 0)
    return out
