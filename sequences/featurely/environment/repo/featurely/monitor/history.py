"""What the monitor saved from earlier runs: `$FEATURELY_HOME/monitor/` (ADR 0009).

    monitor/history.jsonl                       one line per saved run: {"at", "measurements", "alerts"}
    monitor/reports/<yyyymmddTHHMMSSZ>.json     the whole report of that run (featurely.monitor.report)

`featctl monitor run --save` (the monitor-nightly job) appends both; nothing else writes them.
Trends (`parity.mismatch_rate_change`) and rules with `for: N` read the history back: a rule with
`for: 3` fires on the third saved run in a row whose measurement holds. A run at or after the
moment measured is never read as history, so measuring an earlier moment again does not see the
future.

Nothing here names a customer (featurely.monitor.metrics), so the directory is not one erasure
visits (ADR 0012).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
from pathlib import Path

from featurely import clock
from featurely.monitor.metrics import Measurement

DIRECTORY = "monitor"
HISTORY = "history.jsonl"
REPORTS = "reports"


def directory(cfg) -> Path:
    return Path(cfg.home) / DIRECTORY


def history_path(cfg) -> Path:
    return directory(cfg) / HISTORY


def report_path(cfg, at: dt.datetime) -> Path:
    return directory(cfg) / REPORTS / (clock.as_utc(at).strftime("%Y%m%dT%H%M%SZ") + ".json")


@dataclasses.dataclass(frozen=True)
class SavedRun:
    at: dt.datetime
    measurements: tuple[Measurement, ...]
    alerts: tuple[dict, ...]

    def value(self, series: tuple) -> tuple[bool, object]:
        """(measured, value) of one series in this run."""
        for m in self.measurements:
            if m.series == series:
                return True, m.value
        return False, None


class History:
    def __init__(self, runs: list[SavedRun]) -> None:
        self.runs = sorted(runs, key=lambda r: r.at)

    def __len__(self) -> int:
        return len(self.runs)

    def before(self, at: dt.datetime, since: dt.datetime | None = None) -> list[SavedRun]:
        moment = clock.as_utc(at)
        start = clock.as_utc(since) if since else None
        return [r for r in self.runs if r.at < moment and (start is None or r.at >= start)]

    def series(self, series: tuple, at: dt.datetime, since: dt.datetime | None = None) -> list[tuple[dt.datetime, object]]:
        """(at, value) of `series` = (check, metric, ref) in the saved runs before `at`, oldest first;
        runs that did not measure it are left out."""
        out = []
        for run in self.before(at, since):
            measured, value = run.value(series)
            if measured:
                out.append((run.at, value))
        return out

    def latest(self) -> SavedRun | None:
        return self.runs[-1] if self.runs else None


def load(cfg) -> History:
    path = history_path(cfg)
    if not path.is_file():
        return History([])
    runs = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                data = json.loads(line)
                runs.append(SavedRun(at=clock.parse(data["at"]),
                                     measurements=tuple(Measurement.from_dict(m) for m in data.get("measurements") or []),
                                     alerts=tuple(data.get("alerts") or [])))
            except (ValueError, KeyError, TypeError) as exc:
                # a torn last line (a job killed mid-write) costs that run, not the history
                print(f"[monitor] {path}:{number}: skipped, not a saved run ({exc})", flush=True)
    return History(runs)


def save(cfg, report) -> tuple[Path, Path]:
    """Write the run's report file and append the run to the history; the two paths."""
    folder = directory(cfg)
    (folder / REPORTS).mkdir(parents=True, exist_ok=True)
    data = report.as_dict()
    target = report_path(cfg, report.at)
    temp = target.with_name(f".{target.name}.part")
    temp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temp, target)
    line = {"at": data["at"], "measurements": data["measurements"],
            "alerts": [{k: a[k] for k in ("rule", "ref", "severity", "silenced")} for a in data["alerts"]]}
    with open(history_path(cfg), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, sort_keys=True) + "\n")
    return history_path(cfg), target
