"""Chat dialogs: ``{"id": "dlg-<n>", "turns": [{"role": "user"|"assistant", "text"}, ...]}``.

Writers' dialogs and support transcripts share the format; transcripts reach us through the
privacy scrubber (docs/policies/sft-data.md), and each drop's manifest says which scrubber ran.
"""

from __future__ import annotations

from typing import Iterable, Iterator

from nanolm.data import catalog
from nanolm.data.document import Doc, Turn

ROLES = ("system", "user", "assistant")


def documents(records: Iterable[dict], decl: dict) -> Iterator[Doc]:
    for record in records:
        turns = [Turn(t["role"], t.get("text", "")) for t in record.get("turns", []) if t.get("role") in ROLES]
        text = "\n".join(f"{t.role}: {t.text}" for t in turns)
        yield Doc(key=catalog.key_for(decl, record), text=text, turns=turns)
