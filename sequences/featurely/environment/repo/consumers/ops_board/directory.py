"""The zone directory (consumers/ops_board/zones.yaml, ADR 0015): dispatch's delivery zones, the desks
that run them and what the board needs to know about each.

    directory = load()                       # zones.yaml beside this file
    directory.zone("z_mill_02").desk         -> "north"
    directory.board_zones(day)               -> the zones the board shows on `day` without counters
    directory.thresholds("z_mill_02", conf)  -> Thresholds(watch_at=30, busy_at=40)
    problems(directory, registry)            -> what `featctl run ops_board check` reports

A zone is identified by the id the order service sends (registry/entities.yaml, entity `zone`); its
area is the middle of that id. The directory is configuration: it says how dispatch runs a zone, not
what happened in it. Whether a zone had orders today is the online store's to say (the board reads
it through the SDK), and a zone with counters that the directory does not list is still on the board.

Parsing is lenient where it can be: an entry with a bad field is kept with that field empty and the
problem is recorded, so one typo in zones.yaml never takes the whole board down. `problems()` is
the strict view the check, the tests and the API's /v1/directory/problems report.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import math
import re
from pathlib import Path

import yaml

from featurely.errors import UsageError

ZONES = Path(__file__).with_name("zones.yaml")
STATUSES = ("active", "paused", "retired")
ZONE_ID = re.compile(r"^z_([a-z]+)_([0-9]{2})$")

DESK_KEYS = {"name", "channel", "busy_at", "watch_at"}
ZONE_KEYS = {"name", "desk", "opened", "couriers", "neighbours", "status", "until", "retired",
             "busy_at", "watch_at", "note"}


@dataclasses.dataclass(frozen=True)
class Problem:
    """One thing wrong with the directory: `where` is `zones.<id>`, `desks.<id>` or the file."""

    where: str
    what: str

    def __str__(self) -> str:
        return f"{self.where}: {self.what}"

    def as_dict(self) -> dict:
        return {"where": self.where, "what": self.what}


@dataclasses.dataclass(frozen=True)
class Desk:
    id: str
    name: str
    channel: str = ""
    busy_at: int | None = None
    watch_at: int | None = None

    def as_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "channel": self.channel,
                "busy_at": self.busy_at, "watch_at": self.watch_at}


@dataclasses.dataclass(frozen=True)
class Zone:
    id: str
    name: str
    desk: str
    opened: dt.date | None = None
    couriers: int = 0
    neighbours: tuple[str, ...] = ()
    status: str = "active"
    until: dt.date | None = None
    retired: dt.date | None = None
    busy_at: int | None = None
    watch_at: int | None = None
    note: str = ""

    @property
    def area(self) -> str:
        """`mill` for z_mill_02; empty for an id that is not z_<area>_<nn>."""
        match = ZONE_ID.match(self.id)
        return match.group(1) if match else ""

    def runs_on(self, day: dt.date) -> bool:
        """Whether dispatch runs the zone on `day`: opened by then and not retired yet. A paused zone
        still runs (its couriers are reassigned, its orders still count)."""
        if self.opened is not None and self.opened > day:
            return False
        if self.status == "retired":
            return self.retired is not None and self.retired > day
        return True

    def paused_on(self, day: dt.date) -> bool:
        """A paused zone is paused through `until` (inclusive), or until someone sets it active."""
        return self.status == "paused" and (self.until is None or day <= self.until)

    def as_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "desk": self.desk, "area": self.area,
            "opened": self.opened.isoformat() if self.opened else None, "couriers": self.couriers,
            "neighbours": list(self.neighbours), "status": self.status,
            "until": self.until.isoformat() if self.until else None,
            "retired": self.retired.isoformat() if self.retired else None,
            "busy_at": self.busy_at, "watch_at": self.watch_at, "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class Thresholds:
    """Orders today at which a zone reads "watch" and "busy"."""

    watch_at: int
    busy_at: int

    def level(self, orders: int) -> str:
        if orders >= self.busy_at:
            return "busy"
        if orders >= self.watch_at:
            return "watch"
        return "normal"


class Directory:
    """The parsed directory. Zones and desks keep the file's order where it matters to people (a
    desk's zones are listed as the file lists them); ids are what everything else keys on."""

    def __init__(self, desks: dict[str, Desk], zones: dict[str, Zone], parse_problems: list[Problem] | None = None,
                 source: str = "zones.yaml") -> None:
        self.desks = dict(desks)
        self.zones = dict(zones)
        self.parse_problems = list(parse_problems or [])
        self.source = source

    def zone(self, zone_id: str) -> Zone | None:
        return self.zones.get(zone_id)

    def desk(self, desk_id: str) -> Desk | None:
        return self.desks.get(desk_id)

    def board_zones(self, day: dt.date) -> list[str]:
        """The zones the board shows on `day` whether or not they have counters: every zone that runs
        that day, sorted by id."""
        return sorted(z.id for z in self.zones.values() if z.runs_on(day))

    def desk_zones(self, desk_id: str) -> list[Zone]:
        return [z for z in self.zones.values() if z.desk == desk_id]

    def areas(self) -> list[str]:
        return sorted({z.area for z in self.zones.values() if z.area})

    def desk_of(self, zone_id: str) -> str:
        """The zone's desk; "" for a zone the directory does not list."""
        zone = self.zones.get(zone_id)
        return zone.desk if zone else ""

    def thresholds(self, zone_id: str, busy_at: int, watch_share: float) -> Thresholds:
        """The zone's levels: its own busy_at/watch_at, else its desk's, else the board's `busy_at`
        and `watch_share` of the busy level (rounded up). A zone the directory does not list gets
        the board's."""
        zone = self.zones.get(zone_id)
        desk = self.desks.get(zone.desk) if zone else None
        busy = _first(zone.busy_at if zone else None, desk.busy_at if desk else None, busy_at)
        watch = _first(zone.watch_at if zone else None, desk.watch_at if desk else None)
        if watch is None or watch >= busy:
            watch = max(1, math.ceil(busy * watch_share)) if busy > 1 else busy
        return Thresholds(watch_at=min(watch, busy), busy_at=busy)

    def as_dict(self) -> dict:
        return {"desks": [d.as_dict() for d in self.desks.values()],
                "zones": [z.as_dict() for z in sorted(self.zones.values(), key=lambda z: z.id)]}


def _first(*values):
    for value in values:
        if value is not None:
            return value
    return None


# --- parsing ---------------------------------------------------------------------------------------

def _date(value, where: str, field: str, problems: list[Problem]) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError:
        problems.append(Problem(where, f"{field} {value!r} is not a date (YYYY-MM-DD)"))
        return None


def _count(value, where: str, field: str, problems: list[Problem], *, positive: bool) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < (1 if positive else 0):
        problems.append(Problem(where, f"{field} {value!r} is not a {'positive' if positive else 'whole'} number"))
        return None
    return value


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def parse(data: dict | None, source: str = "zones.yaml") -> Directory:
    """A Directory from the YAML document `data`; what cannot be read is a parse problem."""
    problems: list[Problem] = []
    if not isinstance(data, dict):
        return Directory({}, {}, [Problem(source, "is not a mapping with desks and zones")], source)
    desks: dict[str, Desk] = {}
    raw_desks = data.get("desks")
    raw_desks = {} if raw_desks is None else raw_desks
    if not isinstance(raw_desks, dict):
        problems.append(Problem(f"{source}#desks", "is not a mapping of desk ids"))
        raw_desks = {}
    for desk_id, entry in raw_desks.items():
        where = f"desks.{desk_id}"
        entry = entry if isinstance(entry, dict) else {}
        for key in sorted(set(entry) - DESK_KEYS):
            problems.append(Problem(where, f"unknown field {key!r}"))
        desks[str(desk_id)] = Desk(
            id=str(desk_id), name=_text(entry.get("name")), channel=_text(entry.get("channel")),
            busy_at=_count(entry.get("busy_at"), where, "busy_at", problems, positive=True),
            watch_at=_count(entry.get("watch_at"), where, "watch_at", problems, positive=True))
    zones: dict[str, Zone] = {}
    raw_zones = data.get("zones")
    raw_zones = {} if raw_zones is None else raw_zones
    if not isinstance(raw_zones, dict):
        problems.append(Problem(f"{source}#zones", "is not a mapping of zone ids"))
        raw_zones = {}
    for zone_id, entry in raw_zones.items():
        where = f"zones.{zone_id}"
        if not isinstance(entry, dict):
            problems.append(Problem(where, "is not a mapping"))
            entry = {}
        for key in sorted(set(entry) - ZONE_KEYS):
            problems.append(Problem(where, f"unknown field {key!r}"))
        neighbours = entry.get("neighbours") or []
        if not isinstance(neighbours, list):
            problems.append(Problem(where, "neighbours is not a list"))
            neighbours = []
        status = _text(entry.get("status")) or "active"
        zones[str(zone_id)] = Zone(
            id=str(zone_id), name=_text(entry.get("name")), desk=_text(entry.get("desk")),
            opened=_date(entry.get("opened"), where, "opened", problems),
            couriers=_count(entry.get("couriers"), where, "couriers", problems, positive=False) or 0,
            neighbours=tuple(str(n) for n in neighbours), status=status,
            until=_date(entry.get("until"), where, "until", problems),
            retired=_date(entry.get("retired"), where, "retired", problems),
            busy_at=_count(entry.get("busy_at"), where, "busy_at", problems, positive=True),
            watch_at=_count(entry.get("watch_at"), where, "watch_at", problems, positive=True),
            note=_text(entry.get("note")))
    return Directory(desks, zones, problems, source)


def load(path: Path = ZONES) -> Directory:
    """The directory at `path` (default: zones.yaml beside this module). A file that is not YAML is a
    UsageError: the board then cannot say which zones it runs, and says so rather than guess."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except FileNotFoundError as exc:
        raise UsageError(f"no zone directory at {path}") from exc
    except yaml.YAMLError as exc:
        raise UsageError(f"{Path(path).name} is not valid YAML: {exc}") from exc
    return parse(data, Path(path).name)


# --- the check -------------------------------------------------------------------------------------

def problems(directory: Directory, registry=None, *, today: dt.date | None = None) -> list[Problem]:
    """Everything wrong with the directory, parse problems first. With a registry, zone ids are
    checked against the zone entity's id pattern (registry/entities.yaml); with `today`, a paused
    zone whose `until` has passed is reported (it is shown as running again, but the file says
    paused)."""
    found = list(directory.parse_problems)
    if not directory.desks:
        found.append(Problem(directory.source, "lists no desks"))
    for desk in directory.desks.values():
        where = f"desks.{desk.id}"
        if not desk.name:
            found.append(Problem(where, "has no name"))
        if not directory.desk_zones(desk.id):
            found.append(Problem(where, "runs no zone"))
        if desk.busy_at is not None and desk.watch_at is not None and desk.watch_at >= desk.busy_at:
            found.append(Problem(where, f"watch_at {desk.watch_at} is not below busy_at {desk.busy_at}"))
    names: dict[str, str] = {}
    for zone in sorted(directory.zones.values(), key=lambda z: z.id):
        where = f"zones.{zone.id}"
        found.extend(Problem(where, what) for what in _zone_problems(directory, zone, registry, today))
        if zone.name:
            key = zone.name.casefold()
            if key in names:
                found.append(Problem(where, f"has the same name as {names[key]} ({zone.name!r})"))
            else:
                names[key] = zone.id
    return found


def _zone_problems(directory: Directory, zone: Zone, registry, today: dt.date | None) -> list[str]:
    out = []
    if not ZONE_ID.match(zone.id):
        out.append("is not a zone id (z_<area>_<nn>)")
    elif registry is not None and registry.id_kind("zone", zone.id) is None:
        out.append("does not match the zone entity's id pattern (registry/entities.yaml)")
    if not zone.name:
        out.append("has no name")
    if not zone.desk:
        out.append("has no desk")
    elif zone.desk not in directory.desks:
        out.append(f"desk {zone.desk!r} is not one of desks ({', '.join(sorted(directory.desks))})")
    if zone.opened is None:
        out.append("has no opened date")
    if zone.status not in STATUSES:
        out.append(f"status {zone.status!r} is not one of {', '.join(STATUSES)}")
    if zone.status == "paused":
        if not zone.note:
            out.append("is paused without a note saying why")
        if zone.until is not None and today is not None and zone.until < today:
            out.append(f"was paused until {zone.until.isoformat()}: set it active again, or a new until")
    elif zone.until is not None:
        out.append(f"has until {zone.until.isoformat()} but is not paused")
    if zone.status == "retired":
        if zone.retired is None:
            out.append("is retired without a retired date")
        elif zone.opened is not None and zone.retired <= zone.opened:
            out.append(f"retired {zone.retired.isoformat()} is not after opened {zone.opened.isoformat()}")
    elif zone.retired is not None:
        out.append(f"has a retired date ({zone.retired.isoformat()}) but status {zone.status}")
    if zone.busy_at is not None and zone.watch_at is not None and zone.watch_at >= zone.busy_at:
        out.append(f"watch_at {zone.watch_at} is not below busy_at {zone.busy_at}")
    seen = set()
    for other_id in zone.neighbours:
        if other_id in seen:
            out.append(f"lists neighbour {other_id} twice")
            continue
        seen.add(other_id)
        other = directory.zones.get(other_id)
        if other_id == zone.id:
            out.append("lists itself as a neighbour")
        elif other is None:
            out.append(f"neighbour {other_id} is not in the directory")
        elif zone.id not in other.neighbours:
            out.append(f"neighbour {other_id} does not list it back")
        elif other.status == "retired" and zone.status != "retired":
            out.append(f"neighbour {other_id} is retired")
    return out
