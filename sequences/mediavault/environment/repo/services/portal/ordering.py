"""Sorting a listing and cutting it into pages.

A listing is sorted by one value (`sort`) and then by asset id, so that the order is total and the
same on every request: two assets uploaded in the same second keep their places. A record that
has no value for the sort (an upload not yet inspected has no `size_bytes`) comes after every
record that has one, in either order, and those records are in asset id order.

Pages are cut after a position (cursor.py), not at an offset.
"""

from __future__ import annotations

from typing import Callable

import cursor

SORTS = ("created", "updated", "name", "size")
ORDERS = ("desc", "asc")


def _value(sort: str) -> Callable[[dict], object]:
    if sort == "created":
        return lambda r: r.get("created_at")
    if sort == "updated":
        return lambda r: r.get("updated_at") if r.get("updated_at") is not None else r.get("created_at")
    if sort == "name":
        return lambda r: (r.get("original_name") or "").casefold() or None
    if sort == "size":
        return lambda r: r.get("size_bytes")
    raise ValueError(f"no sort {sort!r}")


def sorted_records(records: list[dict], sort: str, order: str) -> list[dict]:
    value = _value(sort)
    present = [r for r in records if value(r) is not None]
    absent = [r for r in records if value(r) is None]
    present.sort(key=lambda r: (value(r), r["asset_id"]), reverse=(order == "desc"))
    absent.sort(key=lambda r: r["asset_id"])
    return present + absent


def _after(record: dict, value: Callable[[dict], object], order: str, last: cursor.Position) -> bool:
    """Whether `record` comes after the position `last` in the listing's order."""
    mine = value(record)
    if last.value is None:                    # the page ended among the records without a value
        return mine is None and record["asset_id"] > last.asset_id
    if mine is None:
        return True
    if type(mine) is not type(last.value) and not (isinstance(mine, (int, float)) and isinstance(last.value, (int, float))):
        raise cursor.bad_cursor("the cursor does not fit this listing; start the listing again")
    if order == "desc":
        return (mine, record["asset_id"]) < (last.value, last.asset_id)
    return (mine, record["asset_id"]) > (last.value, last.asset_id)


def page(records: list[dict], sort: str, order: str, limit: int, after: cursor.Position | None
         ) -> tuple[list[dict], cursor.Position | None]:
    """One page of the sorted records, after `after` (from the start without it), and the position
    to continue from (None when this page is the last)."""
    value = _value(sort)
    ordered = sorted_records(records, sort, order)
    if after is not None:
        ordered = [r for r in ordered if _after(r, value, order, after)]
    shown = ordered[:limit]
    if len(ordered) <= limit:
        return shown, None
    last = shown[-1]
    return shown, cursor.Position(value(last), last["asset_id"])
