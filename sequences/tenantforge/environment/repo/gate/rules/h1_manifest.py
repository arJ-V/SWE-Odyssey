"""H1: the resource manifest is complete.

Every kind in tenancy/resources.yaml has a handler module with the required functions, every
handler module belongs to a kind, and every lifecycle state machine is registered in the manifest
and runs the operation it claims for every kind, in the order it claims.
"""

import json
from pathlib import Path

import yaml

from gate import scan
from gate.engine import Finding

RULE = "H1-manifest"
REQUIRED = ("ensure", "status")
MANIFEST = "tenancy/resources.yaml"


def walk(definition: dict) -> list[dict]:
    """The machine's Task states in the order its main path reaches them (Next and Choice edges)."""
    states, order, queue, seen = definition.get("States", {}), [], [definition.get("StartAt")], set()
    while queue:
        name = queue.pop(0)
        if name in seen or name not in states:
            continue
        seen.add(name)
        state = states[name]
        if state.get("Type") == "Task":
            order.append(state)
        queue += [choice.get("Next") for choice in state.get("Choices", [])]
        queue += [state.get("Default"), state.get("Next")]
    return order


def check(repo: Path) -> list[Finding]:
    findings = []
    manifest = yaml.safe_load((repo / MANIFEST).read_text()) or {}
    kinds = [entry.get("kind") for entry in manifest.get("kinds", [])]
    handlers = repo / "tenancy" / "handlers"
    for kind in kinds:
        path = handlers / f"{kind}.py"
        if not path.is_file():
            findings.append(Finding(RULE, f"{MANIFEST}#{kind}", "kind has no handler module in tenancy/handlers/"))
            continue
        defined = scan.functions(path)
        for name in REQUIRED:
            if name not in defined:
                findings.append(Finding(RULE, scan.rel(repo, path), f"handler has no {name}() function"))
    for path in sorted(handlers.glob("*.py")):
        if path.stem != "__init__" and path.stem not in kinds:
            findings.append(Finding(RULE, scan.rel(repo, path), "handler module is not a kind in the manifest"))

    registered = {}
    for machine in manifest.get("machines", []):
        registered[machine.get("definition")] = machine
    for path in sorted((repo / "machines").glob("*.asl.json")):
        if scan.rel(repo, path) not in registered:
            findings.append(Finding(RULE, scan.rel(repo, path), "state machine is not registered in the manifest"))
    for definition_path, machine in registered.items():
        where = f"{MANIFEST}#{machine.get('name')}"
        path = repo / str(definition_path)
        if not path.is_file():
            findings.append(Finding(RULE, where, f"definition {definition_path} does not exist"))
            continue
        try:
            tasks = walk(json.loads(path.read_text()))
        except ValueError:
            findings.append(Finding(RULE, scan.rel(repo, path), "definition is not JSON"))
            continue
        if not machine.get("covers"):
            findings.append(Finding(RULE, where, "machine does not say which operation it covers the manifest with"))
        for cover in machine.get("covers") or []:
            visited = [(task.get("Parameters") or {}).get("kind") for task in tasks
                       if (task.get("Parameters") or {}).get("op") == cover.get("op")]
            wanted = kinds if cover.get("order") == "forward" else list(reversed(kinds))
            if visited != wanted:
                findings.append(Finding(
                    RULE, scan.rel(repo, path),
                    f"runs {cover.get('op')} for {visited or 'no kinds'}; the manifest ({cover.get('order')}) "
                    f"is {wanted}"))
    return findings
