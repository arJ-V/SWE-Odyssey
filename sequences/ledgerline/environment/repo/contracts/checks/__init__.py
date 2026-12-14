"""Contract checks of this repository's registries (gate/README.md). Each module here defines

    RULE = "<id>"
    def check(repo: pathlib.Path) -> list[tuple[str, str]]     # (where, what) per finding

and bin/ledgerctl verify runs them all after ledger-gate.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path


def load(repo: Path) -> list:
    modules = []
    for path in sorted((repo / "contracts" / "checks").glob("*.py")):
        if path.name.startswith("_"):
            continue
        spec = importlib.util.spec_from_file_location(f"contract_checks.{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not isinstance(getattr(module, "RULE", None), str) or not callable(getattr(module, "check", None)):
            raise SystemExit(f"contracts/checks/{path.name} must define RULE and check(repo)")
        modules.append(module)
    return modules
