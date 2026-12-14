"""Exemptions (ducklint.toml): a finding an exemption names (its model or source; for a finding about a
column, <model>.<column>) is printed as WAIVED and never fails. Every
exemption carries an owner, a ticket and an expiry (printed, never compared with a clock) and must still
match a finding; --floor skips that last rule."""

from __future__ import annotations

from ..config import Config
from ..report import Finding


# Findings about one column: an exemption must name the column (<model>.<column>), not just the model.
COLUMN_RULES = {"H2-columns", "H2-time", "H2-sentinel", "H3-contract", "H4-metric"}


def matches(ex, f: Finding) -> bool:
    if ex.rule != f.rule:
        return False
    if f.rule in COLUMN_RULES:
        return bool(f.obj) and ex.obj in (f.obj, f"{f.subject}.{f.obj}")
    return ex.obj == f.subject


def apply(findings: list[Finding], cfg: Config, floor: bool) -> list[Finding]:
    broken = {i for i, _, _ in cfg.problems}
    used: set[int] = set()
    for f in findings:
        if f.rule == "H1-exemption":
            continue
        for i, ex in enumerate(cfg.exemptions):
            if i not in broken and matches(ex, f):
                f.waived_by = ex.label()
                used.add(i)
                break
    out = list(findings)
    for i, label, missing in cfg.problems:
        out.append(Finding("H1-exemption", "ducklint.toml", 0, label, f"an exemption needs {missing}"))
    if not floor:
        for i, ex in enumerate(cfg.exemptions):
            if i not in used and i not in broken:
                out.append(Finding("H1-exemption", "ducklint.toml", 0, f"{ex.ticket} ({ex.rule} {ex.obj})",
                                   "matches no finding"))
    return out
