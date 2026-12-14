"""Check `nulls`: what each online batch version's run in force holds, against its earlier runs.

Runs are sparse (ADR 0002): an entity with nothing to count is absent, not NULL. A NULL value is a
row the definition produced without a value, and readers get the version's missing-value policy for
it as for an absent entity (ADR 0004). So:

- `null_rate`: NULL values over the rows of the run in force;
- `null_rate_change`: `null_rate` less the mean null rate of the version's earlier runs in the
  history window (a producer that stopped sending a field shows here first);
- `row_change`: the run in force's rows over the median rows of the earlier runs, less 1 (a source
  that stopped landing shows here: -0.5 is half the usual rows).

Rows come from `meta.runs.rows` (what the run recorded), NULLs from the run's table. The check reads
the offline store only.
"""

from __future__ import annotations

import statistics

from featurely.monitor import metrics
from featurely.monitor.context import Context
from featurely.monitor.freshness import in_force, run_rows
from featurely.offline import db

CHECK = "nulls"


def null_counts(con, version, since, until) -> dict:
    """as_of -> NULL values, for the version's runs with cutoffs in [since, until]."""
    if not db.table_exists(con, version.table):
        return {}
    found = con.execute(f"SELECT as_of, count(*) FILTER (WHERE value IS NULL) FROM {version.table} "
                        "WHERE as_of >= ? AND as_of <= ? GROUP BY as_of", [since, until]).fetchall()
    return dict(found)


def measure_version(ctx: Context, con, version) -> list[metrics.Measurement]:
    ref = version.ref
    cutoff = in_force(con, version, ctx.at)
    if cutoff is None:
        return [metrics.missing(CHECK, m.name, ref, "no run in force") for m in metrics.of_check(CHECK)]
    since = min(ctx.window_start, cutoff)
    window = run_rows(con, ref, since, cutoff)
    nulls = null_counts(con, version, since, cutoff)
    current = next((row for row in window if row.as_of == cutoff), None)
    earlier = [row for row in window if ctx.window_start <= row.as_of < cutoff]
    rows = current.rows if current else 0
    rate = (nulls.get(cutoff, 0) / rows) if rows else None
    out = [metrics.Measurement(CHECK, "null_rate", ref, None if rate is None else round(rate, 6),
                               "" if rows else "the run in force has no rows")]
    rates = [nulls.get(row.as_of, 0) / row.rows for row in earlier if row.rows]
    if rate is None or not rates:
        out.append(metrics.missing(CHECK, "null_rate_change", ref, "no earlier run with rows in the window"))
    else:
        out.append(metrics.Measurement(CHECK, "null_rate_change", ref, round(rate - statistics.fmean(rates), 6)))
    counts = [row.rows for row in earlier]
    if not counts or statistics.median(counts) == 0:
        out.append(metrics.missing(CHECK, "row_change", ref, "no earlier run with rows in the window"))
    else:
        usual = statistics.median(counts)
        out.append(metrics.Measurement(CHECK, "row_change", ref, round(rows / usual - 1, 6),
                                       f"{rows} rows, usually {usual:g}"))
    return out


def measure(ctx: Context) -> list[metrics.Measurement]:
    versions = ctx.versions("batch")
    if not versions:
        return []
    out: list[metrics.Measurement] = []
    with ctx.offline() as con:
        for version in versions:
            out.extend(measure_version(ctx, con, version))
    return out
