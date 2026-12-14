# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H3-codec (ADR 0003): every feature version's dtype has a tag in the store's value codec
(featurely/online/codec.py), which is part of the slot contract and does not change."""

from __future__ import annotations

from pathlib import Path

import gate_rules_common as common
from gate.engine import Finding

RULE = "H3-codec"


def check(repo: Path) -> list[Finding]:
    system = common.system(repo)
    if "error" in system:
        return [Finding(RULE, "featurely/online/codec.py", system["error"])]
    tags = system.get("codec", {})
    findings = []
    specs, _ = common.registry(repo)
    for ref, spec in specs.items():
        dtype = str(spec.spec.get("dtype"))
        if "dtype" in spec.spec and not isinstance(tags.get(dtype), str):
            findings.append(Finding(RULE, spec.where, f"dtype {dtype} has no codec tag"))
    return findings
