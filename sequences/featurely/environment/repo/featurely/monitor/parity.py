"""Check `parity`: the store's own parity check (ADR 0006), per version, and its trend.

The monitor does not judge serving against training itself: it runs `featurely.parity.check` for
one version at a time, at the moment measured, with `settings.parity.sample` entities, and records
`mismatch_rate` (mismatched over checked values). A version parity skips (no offline definition)
or checks nothing is not measured, and the note says which.

`mismatch_rate_change` is the rate less its mean over the saved monitor runs of the history window
(featurely.monitor.history): a rate that has always been 0.01 is a known difference; one that went
from 0 to 0.01 overnight is news. With no saved run there is no trend.

The parity check opens the offline store itself, so this check holds no connection of its own.
"""

from __future__ import annotations

import datetime as dt
import statistics

from featurely import clock
from featurely.monitor import metrics
from featurely.monitor.context import Context

CHECK = "parity"


def _run_parity(cfg, at, sample, refs):
    from featurely import parity
    return parity.check(cfg, at=at, sample=sample, refs=refs)


def measure_version(ctx: Context, version, runner) -> list[metrics.Measurement]:
    ref = version.ref
    report = runner(ctx.cfg, ctx.at, ctx.spec.parity_sample, [ref])
    skipped = next((line for line in report.lines if line.startswith("SKIP")), None)
    if skipped or not report.checked:
        why = skipped.split(": ", 1)[-1] if skipped else "parity checked no entity"
        return [metrics.missing(CHECK, "mismatch_rate", ref, why),
                metrics.missing(CHECK, "mismatch_rate_change", ref, why)]
    rate = round(report.mismatched / report.checked, 6)
    out = [metrics.Measurement(CHECK, "mismatch_rate", ref, rate,
                               f"{report.mismatched} of {report.checked} checked")]
    since = clock.as_utc(ctx.at) - dt.timedelta(days=ctx.spec.history_days)
    series = ctx.past.series((CHECK, "mismatch_rate", ref), ctx.at, since) if ctx.past is not None else []
    earlier = [v for _, v in series if v is not None]
    if not earlier:
        out.append(metrics.missing(CHECK, "mismatch_rate_change", ref, "no saved run in the history window"))
    else:
        out.append(metrics.Measurement(CHECK, "mismatch_rate_change", ref, round(rate - statistics.fmean(earlier), 6),
                                       f"mean of {len(earlier)} saved run(s)"))
    return out


def measure(ctx: Context) -> list[metrics.Measurement]:
    runner = ctx.options.get("parity_runner") or _run_parity
    out: list[metrics.Measurement] = []
    for version in ctx.versions():
        out.extend(measure_version(ctx, version, runner))
    return out
