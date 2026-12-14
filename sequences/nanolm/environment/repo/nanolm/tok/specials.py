"""The special-token registry, ``tok/specials.yaml`` (ADR 0003).

Every special token is named, never written as an integer: ``specials.id("<|endoftext|>")``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

REGISTRY = Path(__file__).resolve().parents[2] / "tok" / "specials.yaml"
BASE_VOCAB = 2048
PAD_MULTIPLE = 64

ENDOFTEXT = "<|endoftext|>"
PAD = "<|pad|>"


@lru_cache(maxsize=None)
def entries() -> tuple[dict, ...]:
    data = yaml.safe_load(REGISTRY.read_text()) or {}
    return tuple(dict(e) for e in data.get("specials", []))


def id(name: str) -> int:  # noqa: A001 - the registry's word
    for entry in entries():
        if entry["name"] == name:
            return int(entry["id"])
    raise KeyError(f"no special token {name!r} in tok/specials.yaml")


def name(token_id: int) -> str:
    for entry in entries():
        if int(entry["id"]) == token_id:
            return entry["name"]
    raise KeyError(f"no special token with id {token_id}")


def padded_vocab(n_vocab: int) -> int:
    """The model's embedding rows for a vocabulary of ``n_vocab`` ids: the next multiple of 64."""
    return -(-n_vocab // PAD_MULTIPLE) * PAD_MULTIPLE


def lineage_specials(tokenizer: str, ancestors: list[str]) -> dict[str, int]:
    """The specials a tokenizer version has: those whose ``since`` is the version or an ancestor."""
    versions = {tokenizer, *ancestors}
    return {e["name"]: int(e["id"]) for e in entries() if e["since"] in versions}
