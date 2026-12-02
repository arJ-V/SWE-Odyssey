"""H4: configuration is declared in config/ and read through common/config.py.

Function code does not address the configuration tree in SSM itself. Every setting a function
asks for is declared in config/settings.yaml, and every model in config/models.yaml carries the
same set of values.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from gate import sources
from gate.engine import Finding

RULE = "H4-managed-config"
SETTINGS = "config/settings.yaml"
MODELS = "config/models.yaml"
LOADER = "common/config.py"
TREE = re.compile(r"""["']/fleetpulse/(settings|models|config_version)""")
ASKED = re.compile(r"""\bsetting(?:_int)?\(\s*["']([a-z0-9_]+)["']""")


def check(repo: Path) -> list[Finding]:
    findings = []
    try:
        settings = yaml.safe_load((repo / SETTINGS).read_text())["settings"]
        models = yaml.safe_load((repo / MODELS).read_text())["models"]
    except (OSError, yaml.YAMLError, KeyError, TypeError) as exc:
        return [Finding(RULE, "config/", f"settings.yaml or models.yaml cannot be read: {exc}")]

    for path in sources.python_files(repo, "services", "common"):
        relative = path.relative_to(repo).as_posix()
        for number, line in enumerate(path.read_text().splitlines(), start=1):
            if relative != LOADER and TREE.search(line):
                findings.append(Finding(RULE, f"{relative}:{number}", "addresses the configuration tree in SSM directly"))
            for name in ASKED.findall(line):
                if name not in settings:
                    findings.append(Finding(RULE, f"{relative}:{number}", f"asks for setting {name}, which {SETTINGS} does not declare"))

    def flat(values: dict, prefix: str = "") -> set[str]:
        names = set()
        for name, value in values.items():
            names |= flat(value, f"{prefix}{name}/") if isinstance(value, dict) else {f"{prefix}{name}"}
        return names

    shapes = {model: flat(values or {}) for model, values in models.items()}
    everything = set().union(*shapes.values()) if shapes else set()
    for model, names in sorted(shapes.items()):
        for missing in sorted(everything - names):
            findings.append(Finding(RULE, f"{MODELS}#{model}", f"has no value for {missing}, which other models have"))
    return findings
