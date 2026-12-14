"""Help-desk tickets: ``{"id", "subject", "body", "status", "queue", "meta": {...}}``.

The ticket's text is its subject line and body. Status and queue are kept for reports.
"""

from __future__ import annotations

from typing import Iterable, Iterator

from nanolm.data import catalog
from nanolm.data.document import Doc


def documents(records: Iterable[dict], decl: dict) -> Iterator[Doc]:
    for record in records:
        subject = (record.get("subject") or "").strip()
        body = record.get("body") or ""
        yield Doc(key=catalog.key_for(decl, record), text=f"{subject}\n{body}",
                  meta={"status": record.get("status", ""), "queue": record.get("queue", "")})
