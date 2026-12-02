"""H0: packaged YAML reads the same in a function as on a workstation.

Functions carry no third-party code and read YAML with common/yamlite.py, which understands a
subset of the language. Every .yaml file that is packaged into a function must mean the same
thing to that reader and to a full YAML parser.
"""

from __future__ import annotations

from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "H0-packaged-yaml"


def check(repo: Path) -> list[Finding]:
    findings = []
    reader = source.runtime_yaml(repo)
    files = [p for root in (*source.PACKAGED, "services") for p in sorted((repo / root).rglob("*.yaml"))]
    for path in files:
        where = source.rel(repo, path)
        full, error = source.load_yaml(path)
        if error:
            findings.append(Finding(RULE, where, f"is not valid YAML: {error}"))
            continue
        try:
            subset = reader.loads(path.read_text(encoding="utf-8"))
        except reader.YamlError as exc:
            findings.append(Finding(RULE, where, f"cannot be read by functions (common/yamlite.py): {exc}"))
            continue
        if subset != full:
            findings.append(Finding(RULE, where, "reads differently in functions (common/yamlite.py) than in a YAML parser"))
    return findings
