"""The board's own history: what the board showed, recorded through the day (ADR 0015).

    $FEATURELY_HOME/ops_board/history/<yyyymmdd>.jsonl
        {"at": "<ISO instant>", "ref": "zone_orders_today@1", "zones": {"<zone id>": <orders today>}}

One file per UTC day of the snapshot, one line per snapshot, in the order they were taken. The
service (`featctl run ops_board serve`) records one every `history.snapshot_every`
(board.yaml), `featctl run ops_board snapshot` records one by hand. Dispatch uses the history for the
recent pace and the day's curve on a zone's page; it is the board's record of itself, nothing more:
the counters it read are the online store's, and a snapshot is never read back into the store.

The files hold zone ids and counts only, never a customer. They live in $FEATURELY_HOME like every
artifact of a job, so `featctl deploy --all` (which replaces the home) starts a sandbox without them.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
from pathlib import Path

from featurely import clock
from featurely.errors import UsageError

REF = "zone_orders_today@1"


@dataclasses.dataclass(frozen=True)
class Snapshot:
    at: dt.datetime
    zones: dict[str, int]

    def get(self, zone: str) -> int | None:
        return self.zones.get(zone)

    def as_dict(self) -> dict:
        return {"at": clock.iso(self.at), "ref": REF, "zones": dict(sorted(self.zones.items()))}


@dataclasses.dataclass(frozen=True)
class Day:
    """A day's snapshots, and how many lines of its file could not be read (a torn last line after a
    crash, or a hand edit): they are skipped, never guessed."""

    day: dt.date
    snapshots: list[Snapshot]
    unreadable: int = 0

    def series(self, zone: str) -> list[tuple[dt.datetime, int]]:
        """The zone's (instant, orders today) through the day, where a snapshot has it."""
        return [(s.at, s.zones[zone]) for s in self.snapshots if zone in s.zones]

    def at_or_before(self, at: dt.datetime) -> Snapshot | None:
        found = None
        for snapshot in self.snapshots:
            if snapshot.at <= at:
                found = snapshot
        return found


def root(cfg) -> Path:
    return Path(cfg.home) / "ops_board" / "history"


def path_for(cfg, day: dt.date) -> Path:
    return root(cfg) / f"{day:%Y%m%d}.jsonl"


def _day_of(at: dt.datetime) -> dt.date:
    return clock.as_utc(at).date()


def _parse(line: str) -> Snapshot | None:
    try:
        entry = json.loads(line)
        at = clock.parse(entry["at"])
        zones = {str(z): int(n) for z, n in (entry.get("zones") or {}).items()}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return Snapshot(at, zones)


def read_day(cfg, day: dt.date) -> Day:
    """The snapshots of UTC day `day`, oldest first (an empty Day when there is no file)."""
    path = path_for(cfg, day)
    if not path.is_file():
        return Day(day, [])
    snapshots, unreadable = [], 0
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            snapshot = _parse(line)
            if snapshot is None or _day_of(snapshot.at) != day:
                unreadable += 1
                continue
            snapshots.append(snapshot)
    snapshots.sort(key=lambda s: s.at)
    return Day(day, snapshots, unreadable)


def last(cfg, day: dt.date) -> Snapshot | None:
    snapshots = read_day(cfg, day).snapshots
    return snapshots[-1] if snapshots else None


def record(cfg, zones: dict[str, int], at: dt.datetime) -> Snapshot | None:
    """Append the board's `zones` (zone -> orders today) as the snapshot at `at`. A snapshot at the
    instant of the day's last one is not written again (None): a pinned clock, or two processes on
    one schedule, would otherwise fill the file with copies. One before the day's last is refused:
    the history goes forward."""
    at = clock.as_utc(at)
    previous = last(cfg, _day_of(at))
    if previous is not None:
        if previous.at == at:
            return None
        if previous.at > at:
            raise UsageError(f"the board's history for {_day_of(at)} already has {clock.iso(previous.at)}, "
                             f"after {clock.iso(at)}")
    snapshot = Snapshot(at, {str(z): int(n) for z, n in zones.items()})
    path = path_for(cfg, _day_of(at))
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(snapshot.as_dict(), sort_keys=True) + "\n"
    # One write of one line, flushed: a reader sees the line whole or not at all, and a crash leaves
    # at most a torn last line, which read_day skips.
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())
    return snapshot


def days(cfg) -> list[dt.date]:
    """The UTC days with a history file, oldest first."""
    out = []
    directory = root(cfg)
    if not directory.is_dir():
        return out
    for path in directory.glob("*.jsonl"):
        try:
            out.append(dt.datetime.strptime(path.stem, "%Y%m%d").date())
        except ValueError:
            continue
    return sorted(out)


def prune(cfg, keep_days: int, today: dt.date) -> list[Path]:
    """Delete the files of days more than `keep_days` before `today` (today's is never deleted);
    returns what was deleted."""
    if keep_days < 1:
        raise UsageError("history_days must be at least 1")
    oldest = today - dt.timedelta(days=keep_days - 1)
    removed = []
    for day in days(cfg):
        if day < oldest:
            path = path_for(cfg, day)
            path.unlink()
            removed.append(path)
    return removed
