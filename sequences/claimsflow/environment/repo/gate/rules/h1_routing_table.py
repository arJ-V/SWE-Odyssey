"""H1: the routing table covers every claim exactly once (docs/adr/0001-routing-table.md).

For each line of business and each fraud band, the amount bands in rules/routing.csv must start at
0, follow each other without a gap or an overlap, and end open. The fraud bands in
rules/fraud_bands.csv must do the same over the score. Lines are the ones in model/lines.yaml.
What exactly has to be covered is the generator's knowledge (workflow/generator.py: coverage());
this rule checks every range it reports.
"""

from pathlib import Path

import yaml

from gate.engine import Finding
from workflow import generator

RULE = "H1-routing-table"


def _coverage(ranges, what: str) -> list[str]:
    """Problems of a list of (from, to, where) ranges that should tile [0, infinity)."""
    problems, expected = [], 0
    for low, high, where in sorted(ranges, key=lambda r: r[0]):
        if expected is None:
            problems.append(f"{where}: {what} starts at {low} after an open-ended band")
            break
        if low > expected:
            problems.append(f"{where}: gap in {what} between {expected} and {low}")
        elif low < expected:
            problems.append(f"{where}: {what} overlap below {expected}")
        expected = high
    if expected is not None:
        problems.append(f"{what} has no band from {expected} upwards")
    return problems


def check(repo: Path) -> list[Finding]:
    findings = []
    try:
        bands, rows, cells = generator.band_names(repo), generator.read_rows(repo), generator.coverage(repo)
    except (generator.RoutingError, KeyError, OSError) as exc:
        return [Finding(RULE, "rules/routing.csv", f"cannot be read: {exc}")]
    lines = set((yaml.safe_load((repo / "model" / "lines.yaml").read_text()) or {}).get("lines") or {})
    for row in rows:
        if row["route"] not in generator.ROUTES:
            findings.append(Finding(RULE, row["where"], f"unknown route {row['route']!r}"))
        if row["fraud_band"] not in bands:
            findings.append(Finding(RULE, row["where"], f"unknown fraud band {row['fraud_band']!r}"))
        if row["line"] not in lines:
            findings.append(Finding(RULE, row["where"], f"line {row['line']!r} is not in model/lines.yaml"))
        if row["route"] == "deny" and not row["reason"]:
            findings.append(Finding(RULE, row["where"], "a deny rule has no reason"))
    for where, what, ranges in cells:
        for problem in _coverage(ranges, what):
            findings.append(Finding(RULE, where, problem))
    return findings
