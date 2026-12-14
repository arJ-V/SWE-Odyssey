"""Doubles and fixtures for the ops board's tests: a zone directory of fixture zones (areas alder, birch
and cedar, which no real zone uses), and an SDK double over a dict of orders today.

ZoneClient has the SDK's two reads the board uses, `entities(view)` and `get(ids, refs)`, and the real
registry; a zone without counters comes back as the version's policy fills it (zero), as the SDK's
contract says (ADR 0004).
"""

from __future__ import annotations

import datetime as dt

import yaml

from consumers.ops_board import board as board_module, directory as directory_module
from featurely import policy, registry

UTC = dt.timezone.utc
REF = "zone_orders_today@1"
VIEW = "zone_demand"

DIRECTORY = """
desks:
  east:
    name: East desk
    channel: "#fixture-east"
    busy_at: 20
  west:
    name: West desk
    channel: "#fixture-west"
zones:
  z_alder_01:
    name: Alder Cross
    desk: east
    opened: 2024-01-02
    couriers: 4
    neighbours: [z_alder_02]
  z_alder_02:
    name: Alder Wharf
    desk: east
    opened: 2024-01-02
    couriers: 3
    neighbours: [z_alder_01, z_birch_01]
    busy_at: 12
    watch_at: 8
  z_birch_01:
    name: Birch Hollow
    desk: west
    opened: 2024-05-07
    couriers: 5
    neighbours: [z_alder_02]
  z_birch_02:
    name: Birch End
    desk: west
    opened: 2024-05-07
    couriers: 2
    status: paused
    until: 2026-01-20
    note: bridge works <closed>
  z_cedar_01:
    name: Cedar Old Town
    desk: west
    opened: 2023-03-01
    status: retired
    retired: 2025-06-30
  z_cedar_02:
    name: Cedar Late
    desk: west
    opened: 2026-01-25
    couriers: 1
"""


def directory(text: str = DIRECTORY) -> directory_module.Directory:
    return directory_module.parse(yaml.safe_load(text))


def conf(**changes) -> board_module.BoardConfig:
    base = board_module.BoardConfig(
        title="Fixture board", busy_at=40, watch_share=0.75, refresh_seconds=30, port=0, cache_seconds=10,
        snapshot_every=dt.timedelta(minutes=15), history_days=3, recent_window=dt.timedelta(hours=1),
        day_curve=tuple([1 / 24] * 24), projection_from_share=0.25)
    return board_module.dataclasses.replace(base, **changes)


def at(day: int, hour: int = 0, minute: int = 0) -> dt.datetime:
    """An instant in January 2026 (fixture days; nothing in production is dated by them)."""
    return dt.datetime(2026, 1, day, hour, minute, tzinfo=UTC)


class ZoneClient:
    def __init__(self, orders: dict[str, int], counters: list[str] | None = None) -> None:
        self.registry = registry.load()
        self.orders = dict(orders)
        self.counters = sorted(self.orders if counters is None else counters)
        self.calls: list[list[str]] = []

    def entities(self, view: str) -> list[str]:
        return list(self.counters) if view == VIEW else []

    def get(self, entity_ids, refs, *, fill: bool = True):
        entity_ids = list(entity_ids)
        self.calls.append(entity_ids)
        version = self.registry.version(REF)
        out = {}
        for entity in entity_ids:
            value = self.orders.get(entity)
            out[entity] = {ref: (policy.fill(version, value) if fill else value) for ref in refs}
        return out
