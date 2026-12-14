# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H2-sql-contract (ADR 0001, docs/runbooks/new-feature.md): a feature SQL file takes the named
parameter $as_of (a naive UTC TIMESTAMP) and returns exactly (entity_id VARCHAR, value <the DuckDB
type of its dtype>). Checked by running it against an empty store built from
featurely/offline/staging.sql, with the known_* relations."""

from __future__ import annotations

from pathlib import Path

import gate_rules_common as common
from gate.engine import Finding

RULE = "H2-sql-contract"
TYPES = {"int": "BIGINT", "money": "BIGINT", "float64": "DOUBLE", "bool": "BOOLEAN", "string": "VARCHAR"}


def check(repo: Path) -> list[Finding]:
    findings = []
    specs, _ = common.registry(repo)
    system = common.system(repo)
    if "error" in system:
        return [Finding(RULE, "featurely/offline/staging.sql", system["error"])]
    described = system.get("sql", {})
    for ref, spec in specs.items():
        if not spec.sql or ref not in described:
            continue
        dtype = str(spec.spec.get("dtype"))
        if dtype not in TYPES:
            continue
        result = described[ref]
        if "error" in result:
            findings.append(Finding(RULE, spec.sql, "does not run against the staging schema: "
                                                    + result["error"].splitlines()[0]))
            continue
        got = [tuple(column) for column in result["columns"]]
        expected = [("entity_id", "VARCHAR"), ("value", TYPES[dtype])]
        if got != expected:
            shown = ", ".join(f"{name} {kind}" for name, kind in got)
            findings.append(Finding(RULE, spec.sql, f"returns ({shown}); expected (entity_id VARCHAR, value "
                                                    f"{TYPES[dtype]}) for dtype {dtype}"))
    return findings
