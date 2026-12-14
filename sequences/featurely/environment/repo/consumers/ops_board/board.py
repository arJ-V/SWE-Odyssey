"""The board: one row per zone with its orders today, its level, its desk and its pace (ADR 0015).

    conf = config()                                   # board.yaml
    board = read(cfg, conf)                           # the SDK at the house clock
    board.zones_json()      -> {"z_mill_02": 17, ...} # what `featctl run ops_board --json` prints
    board.only(desk="north").as_dict()

Which zones: every zone the directory runs today (zones.yaml), and every other zone with counters in
the zone view, marked `listed: false`. The board never drops a zone that has counters: a zone the
order service sends before dispatch adds it to the directory is exactly the one the floor must see.

The value is zone_orders_today@1 through the SDK (filled by its policy, ADR 0004), at the house clock
(featurely.clock). Levels, totals, pace and projection are computed here from those values and the
directory; nothing is written back.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from pathlib import Path

import yaml

from consumers.ops_board import directory as directory_module
from consumers.ops_board import history as history_module
from consumers.ops_board import pace
from featurely import clock
from featurely.errors import UsageError

REF = "zone_orders_today@1"
VIEW = "zone_demand"
CONFIG = Path(__file__).with_name("board.yaml")
LEVELS = ("normal", "watch", "busy")


@dataclasses.dataclass(frozen=True)
class BoardConfig:
    title: str
    busy_at: int
    watch_share: float
    refresh_seconds: int
    port: int
    cache_seconds: float
    snapshot_every: dt.timedelta
    history_days: int
    recent_window: dt.timedelta
    day_curve: tuple[float, ...]
    projection_from_share: float


def config(path: Path = CONFIG) -> BoardConfig:
    """board.yaml, checked: a board that cannot say when a zone is busy does not start."""
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    page, api, hist = data.get("page") or {}, data.get("api") or {}, data.get("history") or {}
    try:
        conf = BoardConfig(
            title=str(data.get("title") or "Zone demand"),
            busy_at=int(data["busy_at"]),
            watch_share=float(data.get("watch_share", 0.75)),
            refresh_seconds=int(page.get("refresh_seconds", 30)),
            port=int(api.get("port", 8470)),
            cache_seconds=float(api.get("cache_seconds", 10)),
            snapshot_every=clock.duration(hist.get("snapshot_every", "15m")),
            history_days=int(hist.get("history_days", 14)),
            recent_window=clock.duration(hist.get("recent_window", "1h")),
            day_curve=pace.normalise_curve(data.get("day_curve_percent") or [1] * 24),
            projection_from_share=float(data.get("projection_from_share", 0.25)),
        )
    except KeyError as exc:
        raise UsageError(f"{Path(path).name}: needs {exc.args[0]}") from exc
    except (TypeError, ValueError) as exc:
        raise UsageError(f"{Path(path).name}: {exc}") from exc
    if conf.busy_at < 1:
        raise UsageError(f"{Path(path).name}: busy_at must be at least 1")
    if not 0 < conf.watch_share <= 1:
        raise UsageError(f"{Path(path).name}: watch_share must be in (0, 1]")
    if conf.refresh_seconds < 5:
        raise UsageError(f"{Path(path).name}: page.refresh_seconds below 5 would hammer the online store")
    if conf.snapshot_every < dt.timedelta(minutes=1):
        raise UsageError(f"{Path(path).name}: history.snapshot_every must be at least 1m")
    return conf


@dataclasses.dataclass(frozen=True)
class Row:
    zone: str
    name: str
    desk: str
    area: str
    orders: int
    level: str
    watch_at: int
    busy_at: int
    listed: bool
    status: str             # active, paused, retired (still has counters), or unlisted
    couriers: int
    day_pace: float | None
    recent_pace: float | None
    trend: str
    projected: int | None

    def as_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class Total:
    """A desk's or an area's sums. `projected` sums the zones that have a projection."""

    key: str
    name: str
    zones: int
    orders: int
    busy: int
    watch: int
    couriers: int
    projected: int | None

    def as_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class Board:
    at: dt.datetime
    title: str
    rows: list[Row]
    desks: list[Total]
    areas: list[Total]
    share: float              # the share of the day's orders expected by `at`
    problems: int = 0         # the directory's problems (the page shows a banner)

    def zones_json(self) -> dict[str, int]:
        """{zone: orders today}: the graders' and the scripts' interface (`run ops_board --json`)."""
        return {row.zone: row.orders for row in self.rows}

    def row(self, zone: str) -> Row | None:
        for row in self.rows:
            if row.zone == zone:
                return row
        return None

    @property
    def unlisted(self) -> list[str]:
        return [row.zone for row in self.rows if not row.listed]

    def only(self, *, desk: str | None = None, area: str | None = None, level: str | None = None) -> "Board":
        """The board restricted to a desk, an area and/or a level (totals recomputed)."""
        rows = [r for r in self.rows
                if (desk is None or r.desk == desk) and (area is None or r.area == area)
                and (level is None or r.level == level)]
        return dataclasses.replace(self, rows=rows, desks=_totals(rows, "desk", {d.key: d.name for d in self.desks}),
                                   areas=_totals(rows, "area", {}))

    def as_dict(self) -> dict:
        return {
            "at": clock.iso(self.at), "ref": REF, "title": self.title, "share_of_day": round(self.share, 4),
            "zones": self.zones_json(), "rows": [r.as_dict() for r in self.rows],
            "desks": [d.as_dict() for d in self.desks], "areas": [a.as_dict() for a in self.areas],
            "unlisted": self.unlisted, "directory_problems": self.problems,
        }


def _totals(rows: list[Row], by: str, names: dict[str, str]) -> list[Total]:
    groups: dict[str, list[Row]] = {}
    for row in rows:
        groups.setdefault(getattr(row, by), []).append(row)
    out = []
    for key in sorted(groups):
        members = groups[key]
        projected = [r.projected for r in members if r.projected is not None]
        out.append(Total(
            key=key, name=names.get(key, key or "(no desk)"), zones=len(members),
            orders=sum(r.orders for r in members), busy=sum(1 for r in members if r.level == "busy"),
            watch=sum(1 for r in members if r.level == "watch"), couriers=sum(r.couriers for r in members),
            projected=sum(projected) if projected else None))
    return out


def zones_to_show(directory: directory_module.Directory, counter_zones, day: dt.date) -> list[str]:
    """The directory's zones that run on `day`, and every zone with counters, sorted."""
    return sorted(set(directory.board_zones(day)) | set(counter_zones))


def read_values(client, zones: list[str]) -> dict[str, int]:
    """{zone: orders today} through the SDK (the policy's zero for a zone without counters today)."""
    values = client.get(zones, [REF]) if zones else {}
    return {zone: int(values[zone][REF]) for zone in zones}


def build(conf: BoardConfig, directory: directory_module.Directory, values: dict[str, int], at: dt.datetime,
          *, today: history_module.Day | None = None, problems: int = 0) -> Board:
    """The board at `at` from `values` ({zone: orders today}); `today` is the board's history of
    `at`'s UTC day, for the recent pace (none: no recent pace)."""
    at = clock.as_utc(at)
    day = at.date()
    share = pace.share_through(conf.day_curve, at)
    rows = []
    for zone_id in sorted(values):
        orders = int(values[zone_id])
        zone = directory.zone(zone_id)
        limits = directory.thresholds(zone_id, conf.busy_at, conf.watch_share)
        if zone is None:
            status = "unlisted"
        elif zone.status == "retired":
            status = "retired"
        elif zone.paused_on(day):
            status = "paused"
        else:
            status = "active"
        series = today.series(zone_id) if today is not None else []
        base = pace.recent_base(series, at, conf.recent_window)
        day_rate = pace.day_pace(orders, at)
        recent = pace.recent_pace(orders, base, at)
        area = zone.area if zone else (directory_module.ZONE_ID.match(zone_id).group(1)
                                       if directory_module.ZONE_ID.match(zone_id) else "")
        rows.append(Row(
            zone=zone_id, name=zone.name if zone else "", desk=zone.desk if zone else "", area=area,
            orders=orders, level=limits.level(orders), watch_at=limits.watch_at, busy_at=limits.busy_at,
            listed=zone is not None, status=status, couriers=zone.couriers if zone else 0,
            day_pace=day_rate, recent_pace=recent, trend=pace.trend(day_rate, recent),
            projected=pace.projection(orders, share, conf.projection_from_share)))
    names = {d.id: d.name for d in directory.desks.values()}
    return Board(at=at, title=conf.title, rows=rows, desks=_totals(rows, "desk", names),
                 areas=_totals(rows, "area", {}), share=share, problems=problems)


def read(cfg, conf: BoardConfig | None = None, *, directory: directory_module.Directory | None = None,
         client=None, at: dt.datetime | None = None, with_history: bool = True) -> Board:
    """The board now (or at `at`) from the online store: `client` defaults to the SDK."""
    conf = conf or config()
    directory = directory if directory is not None else directory_module.load()
    if client is None:
        from featurely.sdk import FeatureClient
        client = FeatureClient(cfg)
    at = clock.as_utc(at or clock.now())
    zones = zones_to_show(directory, client.entities(VIEW), at.date())
    values = read_values(client, zones)
    today = history_module.read_day(cfg, at.date()) if with_history else None
    found = directory_module.problems(directory, getattr(client, "registry", None), today=at.date())
    return build(conf, directory, values, at, today=today, problems=len(found))
