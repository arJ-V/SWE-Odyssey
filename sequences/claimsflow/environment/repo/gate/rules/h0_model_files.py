"""H0: the YAML files in model/ and rules/ stay inside what the functions' own loader reads.

The Lambda runtime has no YAML library, so the functions read these files with common/yamlish.py.
A file that a full YAML parser reads differently (or that the loader refuses) would behave one way
in this gate and another way once deployed.
"""

from pathlib import Path

import yaml

from common import yamlish
from gate.engine import Finding

RULE = "H0-model-files"


def check(repo: Path) -> list[Finding]:
    findings = []
    for directory in ("model", "rules"):
        for path in sorted((repo / directory).glob("*.yaml")):
            where = path.relative_to(repo).as_posix()
            try:
                full = yaml.safe_load(path.read_text())
            except yaml.YAMLError as exc:
                findings.append(Finding(RULE, where, f"is not valid YAML ({str(exc).splitlines()[0]})"))
                continue
            try:
                ours = yamlish.load(path)
            except ValueError as exc:
                findings.append(Finding(RULE, where, f"uses YAML the functions' loader does not read ({exc})"))
                continue
            if ours != full:
                findings.append(Finding(RULE, where, "reads differently in the functions' loader than as YAML"))
    return findings
