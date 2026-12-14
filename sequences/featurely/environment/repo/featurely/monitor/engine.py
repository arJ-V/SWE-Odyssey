"""Running the monitor's checks and its rules: `featctl monitor run` and the monitor-nightly job.

    run(cfg, at=None, checks=None, refs=None, ...) -> Report

`checks` defaults to the spec's (`deploy/monitors.yaml` `checks`), in the catalogue's order;
`refs` to every online version. Each check measures, the rules turn measurements into alerts
(featurely.monitor.alerts), and a check that raises is recorded in `report.errors` without
stopping the others: a monitor that dies on the first broken store tells nobody about the rest.
"""

from __future__ import annotations

import time

from featurely.errors import UsageError
from featurely.monitor import alerts as alerts_module
from featurely.monitor import context as context_module
from featurely.monitor import counters, drift, freshness, metrics, nulls, online, parity
from featurely.monitor.report import Report

MEASURES = {
    "freshness": freshness.measure,
    "online": online.measure,
    "counters": counters.measure,
    "nulls": nulls.measure,
    "drift": drift.measure,
    "parity": parity.measure,
}
assert tuple(MEASURES) == metrics.CHECKS


def checks_to_run(spec, asked) -> tuple[str, ...]:
    if not asked:
        return tuple(c for c in metrics.CHECKS if c in spec.checks)
    unknown = [c for c in asked if c not in MEASURES]
    if unknown:
        raise UsageError(f"no check {', '.join(unknown)}; checks: {', '.join(metrics.CHECKS)}")
    return tuple(c for c in metrics.CHECKS if c in asked)


def measure(ctx: context_module.Context, checks) -> tuple[list[metrics.Measurement], dict, dict]:
    found: list[metrics.Measurement] = []
    errors: dict[str, str] = {}
    seconds: dict[str, float] = {}
    for check in checks:
        started = time.monotonic()
        try:
            found.extend(MEASURES[check](ctx))
        except Exception as exc:  # one check's failure is reported, the others still run
            errors[check] = f"{type(exc).__name__}: {exc}"
        seconds[check] = round(time.monotonic() - started, 2)
    return found, errors, seconds


def run(cfg, at=None, checks=None, refs=None, *, spec=None, client=None, options=None, past=None) -> Report:
    ctx = context_module.make(cfg, at=at, refs=refs, spec=spec, client=client, options=options, past=past)
    chosen = checks_to_run(ctx.spec, checks)
    found, errors, seconds = measure(ctx, chosen)
    fired = alerts_module.evaluate(ctx, found)
    return Report(at=ctx.at, checks=chosen, refs=tuple(v.ref for v in ctx.versions()), measurements=found,
                  alerts=fired, errors=errors, seconds=seconds)
