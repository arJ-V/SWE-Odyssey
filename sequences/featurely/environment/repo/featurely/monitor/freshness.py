"""Check `freshness`: each online batch version's runs against the serving rule (ADR 0002) and the lock.

For the moment measured, `t`:

- the run in force is `featurely.offline.runs.in_force`: the version's latest run with C + lag <= t,
  unless t >= C + ttl. None in force means every reader gets the version's missing-value policy;
- `run_age_hours` is t - C of the run in force, `ttl_headroom_hours` its C + ttl - t (served_until
  as meta.runs recorded it for that run);
- `missing_cutoffs` counts the daily cutoffs of the history window that should be served by t
  (C + the version's lag <= t) and have no run in meta.runs: a night whose job failed for this
  version (a night's jobs may fail for one version or for all of them);
- `runs_off_lock` counts the window's runs whose recorded definition hash is not the lock's latest
  record; `in_force_off_lock` flags the run in force. Deploy restates such runs (ADR 0001), so
  either is a run deploy has not reached, or a version deploy refused.

This check reads the offline store only (meta.runs); the online check reads what Redis holds.
"""

from __future__ import annotations

import dataclasses
import datetime as dt

from featurely import clock
from featurely.monitor import metrics
from featurely.monitor.context import Context, hours
from featurely.offline import db, runs

CHECK = "freshness"


@dataclasses.dataclass(frozen=True)
class RunRow:
    as_of: dt.datetime        # naive UTC
    served_from: dt.datetime
    served_until: dt.datetime | None
    definition_sha: str
    rows: int


def run_rows(con, ref: str, since: dt.datetime, until: dt.datetime) -> list[RunRow]:
    """meta.runs of `ref` with cutoffs in [since, until] (naive UTC), oldest first."""
    if not db.table_exists(con, "meta.runs"):
        return []
    found = con.execute("SELECT as_of, served_from, served_until, definition_sha, rows FROM meta.runs "
                        "WHERE ref = ? AND as_of >= ? AND as_of <= ? ORDER BY as_of", [ref, since, until]).fetchall()
    return [RunRow(*row) for row in found]


def in_force(con, version, at) -> dt.datetime | None:
    """The serving rule's run, or None (also when the store has no meta.runs yet)."""
    if not db.table_exists(con, "meta.runs"):
        return None
    return runs.in_force(con, version, at)


def expected_cutoffs(version, start: dt.datetime, at: dt.datetime) -> list[dt.datetime]:
    """The daily cutoffs from `start` (naive UTC) whose run should be served by `at`."""
    lag = version.lag_delta or dt.timedelta(0)
    moment = clock.to_naive_utc(at)
    out, cutoff = [], start
    while cutoff + lag <= moment:
        out.append(cutoff)
        cutoff += dt.timedelta(days=1)
    return out


def measure_version(ctx: Context, con, version) -> list[metrics.Measurement]:
    ref = version.ref
    out: list[metrics.Measurement] = []
    record = ctx.lock.get(ref)
    window = run_rows(con, ref, ctx.window_start, ctx.at_naive)
    by_cutoff = {row.as_of: row for row in window}
    cutoff = in_force(con, version, ctx.at)
    out.append(metrics.Measurement(CHECK, "run_in_force", ref, 1 if cutoff is not None else 0,
                                   "" if cutoff is not None else "no run is served at this moment"))
    current = by_cutoff.get(cutoff) if cutoff is not None else None
    if current is None and cutoff is not None:
        # older than the history window: still the run in force, and still measured
        older = run_rows(con, ref, cutoff, cutoff)
        current = older[0] if older else None
    if current is None:
        out.append(metrics.missing(CHECK, "run_age_hours", ref, "no run in force"))
        out.append(metrics.missing(CHECK, "ttl_headroom_hours", ref, "no run in force"))
    else:
        out.append(metrics.Measurement(CHECK, "run_age_hours", ref, hours(ctx.at_naive - current.as_of)))
        if current.served_until is None:
            out.append(metrics.missing(CHECK, "ttl_headroom_hours", ref, "the version has no ttl"))
        else:
            out.append(metrics.Measurement(CHECK, "ttl_headroom_hours", ref,
                                           hours(current.served_until - ctx.at_naive)))
    gaps = [c for c in expected_cutoffs(version, ctx.window_start, ctx.at) if c not in by_cutoff]
    note = ""
    if gaps:
        note = "no run for " + ", ".join(clock.iso(c)[:10] for c in gaps[:5]) + (" ..." if len(gaps) > 5 else "")
    out.append(metrics.Measurement(CHECK, "missing_cutoffs", ref, len(gaps), note))
    if record is None:
        out.append(metrics.missing(CHECK, "runs_off_lock", ref, "not in registry/registry.lock"))
        out.append(metrics.missing(CHECK, "in_force_off_lock", ref, "not in registry/registry.lock"))
        return out
    off = [row for row in window if row.definition_sha != record.sha256]
    out.append(metrics.Measurement(CHECK, "runs_off_lock", ref, len(off),
                                   "recorded " + ", ".join(sorted({r.definition_sha[:12] for r in off})) if off else ""))
    if current is None:
        out.append(metrics.missing(CHECK, "in_force_off_lock", ref, "no run in force"))
    else:
        out.append(metrics.Measurement(CHECK, "in_force_off_lock", ref,
                                       0 if current.definition_sha == record.sha256 else 1))
    return out


def measure(ctx: Context) -> list[metrics.Measurement]:
    out: list[metrics.Measurement] = []
    versions = ctx.versions("batch")
    if not versions:
        return out
    with ctx.offline() as con:
        for version in versions:
            out.extend(measure_version(ctx, con, version))
    return out
