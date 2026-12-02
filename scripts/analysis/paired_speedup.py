#!/usr/bin/env python3
"""Experience speedup from paired runs of chain sequences (docs/PRINCIPLES.md, section 2).

    python3 scripts/analysis/paired_speedup.py segments.csv [more.csv ...] \\
        --exp-job NAME_OR_GLOB --fresh-jobs GLOB [--metric it_delta_net] [--json OUT]

Input: rows written by `odyssey account` for the two arms of `compile_atlas.py --design paired`:
the experienced arm (one task per sequence, the whole chain in one resumed session) and the fresh
arm (one task per ticket, a new agent from the same start state). --exp-job and --fresh-jobs
select the rows of each arm by job name (shell-style patterns).

For every ticket the pair is (fresh work, experienced work); tickets are joined on sequence and
ticket id. A pair counts when both arms solved the ticket (reward 1). With several runs of an arm
for one ticket, that arm's work is the geometric mean over its solved runs.

    speedup = exp(mean over pairs at chain position >= 2 of log(fresh / experienced))

1.00x means experience bought nothing; higher is better. Failures are never folded in: the solve
rate of each arm is printed beside the speedup. Position 1 has no history in either arm, so its
pairs are the placebo and must come out near 1.00x; they are printed, not included.

Rows whose exception is an infrastructure error (a rate limit, a non-zero agent exit, a grader
error, a step that never ran) are dropped from both the speedup and the solve rates, and counted.
Hint-test rows (tasks compiled with --hints) are ticket QA and are never read. Rows of a ticket
with role "setup" (it runs in the chain so later tickets start from its change, but it is not a
scored ticket) are left out of the pairs and the solve rates, and counted.
The interval is a 95% percentile bootstrap (fixed seed): over sequences when the rows cover
several sequences, otherwise over pairs.
"""

from __future__ import annotations

import argparse
import collections
import csv
import fnmatch
import json
import math
import random
import sys
from pathlib import Path

METRICS = ("it_delta_net", "n_llm_calls", "agent_seconds", "sdc_usd")
INFRA_EXCEPTIONS = {"ApiRateLimitError", "NonZeroAgentExitCodeError", "not_run"}
RESAMPLES = 5000
SEED = 20261125


def load(paths: list[Path]) -> list[dict]:
    rows = []
    for path in paths:
        with open(path, newline="") as handle:
            rows.extend(csv.DictReader(handle))
    return rows


def is_infra(row: dict) -> bool:
    return row.get("exception", "") in INFRA_EXCEPTIONS or row.get("grader_error", "") == "true"


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _geomean(values: list[float]) -> float:
    return math.exp(sum(math.log(v) for v in values) / len(values))


def is_hinted(row: dict) -> bool:
    """A hint-test run (compile --hints): ticket QA, never part of a benchmark score."""
    return "hints" in row.get("arm", "").split("-")


def arm_rows(rows: list[dict], pattern: str) -> list[dict]:
    return [r for r in rows if fnmatch.fnmatchcase(r.get("job", ""), pattern) and not is_hinted(r)]


def summarize(exp_rows: list[dict], fresh_rows: list[dict], metric: str) -> dict:
    dropped = collections.Counter()
    positions: dict[tuple[str, str], int] = {}
    work = {"exp": collections.defaultdict(list), "fresh": collections.defaultdict(list)}
    runs = {"exp": collections.Counter(), "fresh": collections.Counter()}
    solved = {"exp": collections.Counter(), "fresh": collections.Counter()}
    setup = set()
    for arm, arm_set in (("exp", exp_rows), ("fresh", fresh_rows)):
        for row in arm_set:
            key = (row.get("sequence", ""), row.get("ticket", ""))
            if row.get("role") == "setup":
                setup.add(key)
                continue
            if not key[1]:
                dropped[f"{arm}: no ticket"] += 1
                continue
            if arm == "exp":
                position = _number(row.get("position"))
                if position is not None:
                    positions.setdefault(key, int(position))
            if is_infra(row):
                dropped[f"{arm}: {row.get('exception') or 'grader_error'}"] += 1
                continue
            runs[arm][key] += 1
            if _number(row.get("reward")) != 1:
                continue
            solved[arm][key] += 1
            value = _number(row.get(metric))
            if value is None or value <= 0:
                dropped[f"{arm}: solved but no {metric}"] += 1
                continue
            work[arm][key].append(value)

    pairs = []
    for key in sorted(set(work["exp"]) & set(work["fresh"])):
        fresh, exp = _geomean(work["fresh"][key]), _geomean(work["exp"][key])
        pairs.append({"sequence": key[0], "ticket": key[1], "position": positions.get(key),
                      "fresh": fresh, "experienced": exp, "log_ratio": math.log(fresh / exp)})
    headline = [p for p in pairs if p["position"] is not None and p["position"] >= 2]
    placebo = [p for p in pairs if p["position"] == 1]

    def mean_log(items: list[dict]) -> float | None:
        return sum(p["log_ratio"] for p in items) / len(items) if items else None

    def rate(arm: str) -> tuple[int, int]:
        return sum(solved[arm].values()), sum(runs[arm].values())

    low = high = None
    sequences = sorted({p["sequence"] for p in headline})
    if len(headline) >= 2:
        rng = random.Random(SEED)
        means = []
        if len(sequences) > 1:
            by_seq = {s: [p for p in headline if p["sequence"] == s] for s in sequences}
            for _ in range(RESAMPLES):
                sample = [p for s in rng.choices(sequences, k=len(sequences)) for p in by_seq[s]]
                means.append(mean_log(sample))
        else:
            for _ in range(RESAMPLES):
                means.append(mean_log(rng.choices(headline, k=len(headline))))
        means.sort()
        low, high = means[int(0.025 * len(means))], means[min(len(means) - 1, int(0.975 * len(means)))]

    def x(value: float | None) -> float | None:
        return None if value is None else math.exp(value)

    by_position = collections.defaultdict(list)
    for p in pairs:
        if p["position"] is not None:
            by_position[p["position"]].append(p)
    exp_solved, exp_runs = rate("exp")
    fresh_solved, fresh_runs = rate("fresh")
    return {
        "metric": metric,
        "speedup": x(mean_log(headline)), "interval": [x(low), x(high)],
        "interval_over": "sequences" if len(sequences) > 1 else "pairs",
        "pairs": len(headline), "sequences": len(sequences),
        "placebo": x(mean_log(placebo)), "placebo_pairs": len(placebo),
        "solved_experienced": [exp_solved, exp_runs], "solved_fresh": [fresh_solved, fresh_runs],
        "fresh_work_per_ticket": _geomean([p["fresh"] for p in headline]) if headline else None,
        "by_position": {str(k): {"speedup": x(mean_log(v)), "pairs": len(v)} for k, v in sorted(by_position.items())},
        "dropped": dict(sorted(dropped.items())),
        "setup_tickets": [f"{s}/{t}" for s, t in sorted(setup)],
        "pair_rows": pairs,
    }


def line(summary: dict) -> str:
    def x(value):
        return "n/a" if value is None else f"{value:.2f}x"

    def frac(pair):
        return f"{pair[0]}/{pair[1]}" + (f" ({100 * pair[0] / pair[1]:.0f}%)" if pair[1] else "")

    low, high = summary["interval"]
    dropped = ", ".join(f"{k}: {v}" for k, v in summary["dropped"].items()) or "none"
    work = summary["fresh_work_per_ticket"]
    return (f"experience speedup {x(summary['speedup'])} [{x(low)}, {x(high)}] over {summary['interval_over']} "
            f"({summary['pairs']} solved pairs, {summary['metric']}) | solved experienced "
            f"{frac(summary['solved_experienced'])}, fresh {frac(summary['solved_fresh'])} | fresh work per ticket "
            f"{'n/a' if work is None else format(work, ',.4g')} | placebo (position 1) {x(summary['placebo'])} "
            f"({summary['placebo_pairs']} pairs) | dropped: {dropped}"
            + (f" | setup tickets, not scored: {len(summary['setup_tickets'])}" if summary.get("setup_tickets") else ""))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("segments", nargs="+", type=Path)
    parser.add_argument("--exp-job", required=True, help="job name (or pattern) of the experienced arm")
    parser.add_argument("--fresh-jobs", required=True, help="job name pattern of the fresh arm")
    parser.add_argument("--metric", choices=METRICS, default="it_delta_net")
    parser.add_argument("--json", type=Path, help="also write the full summary (pairs, by position) here")
    args = parser.parse_args(argv)

    rows = load(args.segments)
    exp_rows, fresh_rows = arm_rows(rows, args.exp_job), arm_rows(rows, args.fresh_jobs)
    if not exp_rows or not fresh_rows:
        print(f"no rows for {'--exp-job ' + args.exp_job if not exp_rows else '--fresh-jobs ' + args.fresh_jobs}",
              file=sys.stderr)
        return 1
    summary = summarize(exp_rows, fresh_rows, args.metric)
    print(line(summary))
    if args.json:
        args.json.write_text(json.dumps(summary, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
