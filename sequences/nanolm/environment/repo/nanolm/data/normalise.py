"""Document text normalisation before keys are compared and before tokenizing (ADR 0004).

Line endings become ``\n``, trailing spaces go, runs of three or more blank lines shrink to two,
and the text is stripped. Unicode normalisation is the tokenizer's job (its normaliser).
"""

from __future__ import annotations

import re

_TRAILING = re.compile(r"[ \t]+\n")
_BLANKS = re.compile(r"\n{3,}")


def text(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = _TRAILING.sub("\n", value)
    value = _BLANKS.sub("\n\n", value)
    return value.strip()


def content_hash(value: str) -> str:
    import hashlib
    return hashlib.sha256(text(value).encode("utf-8")).hexdigest()
