"""Masks: which tokens are trained on (labels) and which positions may attend to which.

Label masks are decided per turn when a dialog set is built (docs/policies/sft-data.md): only the
assistant's turns are targets. Attention masks are built per batch by the model.
"""

from __future__ import annotations

import torch

TARGET_ROLES = ("assistant",)


def turn_label_mask(role: str, text: str, n_tokens: int) -> list[int]:
    """1 for each token of the turn that is a training target, else 0."""
    if role in TARGET_ROLES:
        return [1] * n_tokens
    return [0] * n_tokens


def causal(t: int, device=None) -> torch.Tensor:
    """Boolean (t, t): position i may attend to positions 0..i."""
    return torch.ones(t, t, dtype=torch.bool, device=device).tril()


def attention_mask(idx: torch.Tensor) -> torch.Tensor:
    """Boolean (batch, 1, t, t) attention mask for a batch of token ids."""
    b, t = idx.shape
    return causal(t, idx.device).expand(b, 1, t, t)
