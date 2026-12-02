"""H2: the pipeline runs the stages listed in pipeline/stages.yaml, and every stage can be undone."""

import ast
from pathlib import Path

import yaml

from gate.engine import Finding

RULE = "H2-pipeline-stages"


def _functions(path: Path) -> set[str]:
    return {node.name for node in ast.parse(path.read_text()).body if isinstance(node, ast.FunctionDef)}


def check(repo: Path) -> list[Finding]:
    findings = []
    listed = list((yaml.safe_load((repo / "pipeline" / "stages.yaml").read_text()) or {}).get("stages") or [])
    directory = repo / "pipeline" / "stages"
    for name in listed:
        path = directory / f"{name}.py"
        where = f"pipeline/stages/{name}.py"
        if listed.count(name) > 1:
            findings.append(Finding(RULE, "pipeline/stages.yaml", f"lists stage {name} more than once"))
        if not path.is_file():
            findings.append(Finding(RULE, "pipeline/stages.yaml", f"lists stage {name}, which has no module {where}"))
            continue
        functions = _functions(path)
        for required in ("run", "rollback"):
            if required not in functions:
                findings.append(Finding(RULE, where, f"stage {name} has no {required}()"))
    for path in sorted(directory.glob("*.py")):
        if path.stem != "__init__" and path.stem not in listed:
            findings.append(Finding(RULE, f"pipeline/stages/{path.name}", "is a stage that pipeline/stages.yaml does not list"))
    return findings
