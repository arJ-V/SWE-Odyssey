"""What an erasure step found or removed: one line per place that held the customer's data."""

from __future__ import annotations

import dataclasses

STORES = ("landing", "offline", "online", "artifacts")


@dataclasses.dataclass(frozen=True)
class Found:
    store: str          # one of STORES
    where: str          # a batch file, a table, a key, an artifact file
    count: int          # events, rows, keys or lines
    note: str = ""

    def line(self) -> str:
        unit = {"landing": "event(s)", "offline": "row(s)", "online": "key(s)", "artifacts": "line(s)"}[self.store]
        return f"{self.store:9} {self.where}: {self.count} {unit}" + (f" ({self.note})" if self.note else "")


@dataclasses.dataclass
class Survey:
    """Everything found for one customer id, by store."""

    entity_id: str
    found: list[Found] = dataclasses.field(default_factory=list)
    notes: list[str] = dataclasses.field(default_factory=list)

    def add(self, items) -> None:
        self.found.extend(items)

    def totals(self) -> dict[str, int]:
        out = {store: 0 for store in STORES}
        for item in self.found:
            out[item.store] += item.count
        return out

    def total(self) -> int:
        return sum(item.count for item in self.found)

    def empty(self) -> bool:
        return self.total() == 0

    def lines(self, limit: int = 40) -> list[str]:
        out = [item.line() for item in self.found[:limit]]
        if len(self.found) > limit:
            out.append(f"... and {len(self.found) - limit} more place(s)")
        totals = self.totals()
        out.append("total: " + ", ".join(f"{store} {totals[store]}" for store in STORES))
        out += [f"note: {note}" for note in self.notes]
        return out
