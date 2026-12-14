"""The privacy scrubber (version 2.1) as the support-transcript export runs it.

The scrubber replaces personal data in transcripts with a placeholder naming its kind, for example
``[REDACTED:email]``. Transcripts arrive already scrubbed: nanolm never sees the original text,
and never tries to restore it. The data policy for scrubbed text is docs/policies/sft-data.md.
"""

from __future__ import annotations

import re

VERSION = "2.1"
KINDS = ("name", "email", "phone", "card", "address", "account")
PLACEHOLDER = re.compile(r"\[REDACTED:[a-z_]+\]")

_RULES = (
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("card", re.compile(r"\b(?:\d[ -]?){13,16}\b")),
    ("phone", re.compile(r"\+?\d[\d ().-]{7,}\d")),
)


def scrub(text: str) -> str:
    """Scrub ``text`` the way the export does (used by tests and fixtures)."""
    for kind, rule in _RULES:
        text = rule.sub(f"[REDACTED:{kind}]", text)
    return text


def find(text: str) -> list[str]:
    return PLACEHOLDER.findall(text)
