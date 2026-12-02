"""H1: every function in infra/functions.yaml is complete and loads its layers first.

An entry needs a source directory with the handler module, a role policy in iam/<role>.json and a
deploy component that exists. The handler module must call runtime.layers.load() before it
imports shared code, because that call is what makes the layer importable.
"""

import ast
from pathlib import Path

import yaml

from gate.engine import Finding

RULE = "H1-function-registry"
FUNCTIONS = "infra/functions.yaml"


def _loads_layers_first(source: str) -> bool:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    loaded = False
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            func = node.value.func
            if isinstance(func, ast.Attribute) and func.attr == "load" and isinstance(func.value, ast.Name) and func.value.id == "layers":
                loaded = True
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [node.module or ""] if isinstance(node, ast.ImportFrom) else [n.name for n in node.names]
            if any(name.split(".")[0] == "common" for name in names) and not loaded:
                return False
    return loaded


def check(repo: Path) -> list[Finding]:
    try:
        functions = (yaml.safe_load((repo / FUNCTIONS).read_text()) or {}).get("functions") or {}
    except (OSError, yaml.YAMLError, AttributeError):
        return []          # H1-layer-pins reports an unreadable registry
    findings = []
    for name, entry in sorted(functions.items()):
        where = f"{FUNCTIONS}#{name}"
        missing = [key for key in ("component", "source", "handler", "role") if not entry.get(key)]
        if missing:
            findings.append(Finding(RULE, where, f"has no {', '.join(missing)}"))
            continue
        module = repo / entry["source"] / (entry["handler"].split(".")[0] + ".py")
        if not module.is_file():
            findings.append(Finding(RULE, where, f"handler module {module.relative_to(repo).as_posix()} does not exist"))
        elif not _loads_layers_first(module.read_text()):
            findings.append(Finding(RULE, module.relative_to(repo).as_posix(),
                                    "imports shared code before runtime.layers.load() has run"))
        if not (repo / "iam" / f"{entry['role']}.json").is_file():
            findings.append(Finding(RULE, where, f"role policy iam/{entry['role']}.json does not exist"))
        if not (repo / "deploy" / "components" / f"{entry['component']}.py").is_file():
            findings.append(Finding(RULE, where, f"component deploy/components/{entry['component']}.py does not exist"))
    return findings
