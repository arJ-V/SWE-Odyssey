"""One run of the monitor: what it measured, what fired, and what it could not measure.

    report.as_dict()   the JSON `featctl monitor run --json` prints and `--save` keeps
    report.lines()     the text on the terminal: alerts first, then one table per check

A check that fails (the offline store missing, Redis refusing the user) does not stop the others:
its error is in `errors`, and `featctl monitor run` exits 3 when there is one, whatever the alerts.
"""

from __future__ import annotations

import dataclasses
import datetime as dt

from featurely import clock
from featurely.monitor import metrics
from featurely.monitor.alerts import Alert, worst


@dataclasses.dataclass
class Report:
    at: dt.datetime
    checks: tuple[str, ...]
    refs: tuple[str, ...]
    measurements: list[metrics.Measurement]
    alerts: list[Alert]
    errors: dict[str, str] = dataclasses.field(default_factory=dict)
    seconds: dict[str, float] = dataclasses.field(default_factory=dict)

    @property
    def worst(self) -> str | None:
        return worst(self.alerts)

    def of_check(self, check: str) -> list[metrics.Measurement]:
        return [m for m in self.measurements if m.check == check]

    def value(self, check: str, metric: str, ref: str | None):
        for m in self.measurements:
            if m.series == (check, metric, ref):
                return m.value
        raise KeyError((check, metric, ref))

    def as_dict(self) -> dict:
        return {
            "at": clock.iso(self.at),
            "checks": list(self.checks),
            "refs": list(self.refs),
            "measurements": [m.as_dict() for m in self.measurements],
            "alerts": [a.as_dict() for a in self.alerts],
            "errors": dict(self.errors),
            "seconds": dict(self.seconds),
            "worst": self.worst,
        }

    # --- text -------------------------------------------------------------------------------------
    def headline(self) -> str:
        live = sum(1 for a in self.alerts if not a.silenced)
        silenced = len(self.alerts) - live
        text = (f"monitor at {clock.iso(self.at)}: {len(self.checks)} check(s), {len(self.refs)} version(s), "
                f"{len(self.measurements)} measurement(s), {live} alert(s)")
        if silenced:
            text += f", {silenced} silenced"
        if self.errors:
            text += f", {len(self.errors)} check(s) failed"
        return text

    def lines(self, notes: bool = False) -> list[str]:
        out = [self.headline()]
        out += [a.line() for a in self.alerts]
        for check, error in sorted(self.errors.items()):
            out.append(f"ERROR    {check}: {error}")
        for check in self.checks:
            if check in self.errors:
                continue
            out.append("")
            out += table(check, self.of_check(check), notes)
        return out


def _shown(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.4g}"
    return str(value)


def table(check: str, found: list[metrics.Measurement], notes: bool = False) -> list[str]:
    """One check's measurements: a row per ref (the store's on a row of its own), a column per metric."""
    names = [m.name for m in metrics.of_check(check) if any(x.metric == m.name for x in found)]
    if not names:
        return [f"{check}: nothing measured"]
    refs: list[str | None] = []
    for m in found:
        if m.ref not in refs:
            refs.append(m.ref)
    cells = {(m.ref, m.metric): m for m in found}
    widths = [max(len(n), 8) for n in names]
    out = [f"{check}", "  " + f"{'ref':34} " + " ".join(n.rjust(w) for n, w in zip(names, widths))]
    for ref in refs:
        row = [_shown(cells[(ref, n)].value) if (ref, n) in cells else "" for n in names]
        out.append("  " + f"{(ref or '(store)'):34} " + " ".join(v.rjust(w) for v, w in zip(row, widths)))
    if notes:
        for m in found:
            if m.note:
                out.append(f"    {m.ref or '(store)'} {m.metric}: {m.note}")
    return out
