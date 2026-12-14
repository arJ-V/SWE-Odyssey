"""Text normalisers a tokenizer version can declare (ADR 0003).

``none`` (tok-v1) passes text through; ``nfkc`` (tok-v2 and later) applies Unicode NFKC, so that
full-width forms, ligatures and compatibility characters share tokens with their plain forms.
"""

from __future__ import annotations

import unicodedata

NORMALISERS = ("none", "nfkc")


def apply(name: str, text: str) -> str:
    if name == "none":
        return text
    if name == "nfkc":
        return unicodedata.normalize("NFKC", text)
    raise ValueError(f"unknown normaliser {name!r} (known: {', '.join(NORMALISERS)})")
