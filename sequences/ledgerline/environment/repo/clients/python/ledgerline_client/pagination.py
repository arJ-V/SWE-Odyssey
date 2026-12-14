"""Pages of the merchant portal's lists: `Page` is one answer, `iterate()` follows `next_cursor` to
the end. A cursor is opaque and names a position in the append-only ledger, so a slow walk never
skips or repeats an item.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Page:
    items: list[dict]
    next_cursor: str | None
    answer: dict = field(default_factory=dict)

    @property
    def last(self) -> bool:
        return not self.next_cursor

    @classmethod
    def of(cls, answer: dict, key: str) -> "Page":
        return cls(items=list(answer.get(key) or []), next_cursor=answer.get("next_cursor"), answer=answer)


def iterate(fetch, *, max_pages: int | None = None):
    """Every item of a list. `fetch(cursor)` returns one Page (cursor None for the first)."""
    cursor, pages = None, 0
    while True:
        page = fetch(cursor)
        pages += 1
        yield from page.items
        if page.last or (max_pages is not None and pages >= max_pages):
            return
        if page.next_cursor == cursor:
            raise RuntimeError("the API answered the same cursor twice; stopping instead of looping")
        cursor = page.next_cursor
