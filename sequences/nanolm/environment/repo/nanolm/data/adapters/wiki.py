"""Wiki pages: ``{"id": "pg-<n>", "title", "text", "meta": {...}}``."""

from __future__ import annotations

from typing import Iterable, Iterator

from nanolm.data import catalog
from nanolm.data.document import Doc


def documents(records: Iterable[dict], decl: dict) -> Iterator[Doc]:
    for record in records:
        title = (record.get("title") or "").strip()
        body = record.get("text") or ""
        text = f"{title}\n\n{body}" if title else body
        yield Doc(key=catalog.key_for(decl, record), text=text)
