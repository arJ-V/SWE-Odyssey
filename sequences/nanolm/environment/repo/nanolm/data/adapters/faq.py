"""FAQ entries: ``{"id": "q-<n>", "question", "answer"}``."""

from __future__ import annotations

from typing import Iterable, Iterator

from nanolm.data import catalog
from nanolm.data.document import Doc


def documents(records: Iterable[dict], decl: dict) -> Iterator[Doc]:
    for record in records:
        text = f"Q: {record.get('question', '').strip()}\nA: {record.get('answer', '').strip()}"
        yield Doc(key=catalog.key_for(decl, record), text=text)
