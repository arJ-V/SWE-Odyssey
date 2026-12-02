"""One change from the table stream, as the projections see it."""

from __future__ import annotations

from model import table
from model.entities import BULK_ORIGIN


class Change:
    """A stream record: what kind of change, on which entity, and the item before and after."""

    def __init__(self, record: dict):
        data = record["dynamodb"]
        self.event_name = record["eventName"]
        self.keys = table.from_wire(data["Keys"])
        self.new = table.from_wire(data.get("NewImage"))
        self.old = table.from_wire(data.get("OldImage"))
        self.entity = (self.new or self.old or {}).get("entity")

    @property
    def is_insert(self) -> bool:
        return self.event_name == "INSERT"

    @property
    def is_bulk(self) -> bool:
        """Items loaded in bulk are not projected one by one: a bulk load ends with a rebuild."""
        return (self.new or self.old or {}).get("origin") == BULK_ORIGIN
