"""R1: the registries in contracts/ read the same everywhere (docs/adr/0008-registries.md).

Functions read the YAML registries with common/yamlish.py; tools may use a full YAML parser. A
registry file is accepted only when both readings agree.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

RULE = "R1-registry-format"


def check(repo: Path) -> list[tuple[str, str]]:
    import yaml
    spec = importlib.util.spec_from_file_location("check_yamlish", repo / "common" / "yamlish.py")
    yamlish = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(yamlish)
    findings = []
    for path in sorted((repo / "contracts").rglob("*.yaml")):
        relative = path.relative_to(repo).as_posix()
        text = path.read_text()
        try:
            full = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            findings.append((relative, f"is not valid YAML: {str(exc).splitlines()[0]}"))
            continue
        try:
            subset = yamlish.loads(text)
        except yamlish.YamlishError as exc:
            findings.append((relative, f"uses YAML that common/yamlish.py does not read ({exc})"))
            continue
        if subset != full:
            findings.append((relative, "reads differently with common/yamlish.py than with a full YAML parser"))
    return findings
