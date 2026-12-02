"""API routes: api/routes.yaml and the route table of the content service describe the same API."""

import ast
from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "API-routes"

REGISTRY = "api/routes.yaml"
HANDLERS = "services/content/routes.py"
FUNCTION = "nd-content"
FUNCTIONS = ("nd-content", "nd-indexer")


def handler_routes(tree: ast.AST) -> set[tuple[str, str]]:
    routes = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "ROUTES" for t in node.targets) \
                and isinstance(node.value, ast.Dict):
            for key in node.value.keys:
                if isinstance(key, ast.Tuple) and len(key.elts) == 2 and all(isinstance(e, ast.Constant) for e in key.elts):
                    routes.add((key.elts[0].value, key.elts[1].value))
    return routes


def check(repo: Path) -> list[Finding]:
    findings = []
    spec = source.load_yaml(repo / REGISTRY) or {}
    if not isinstance(spec.get("release"), int) or spec["release"] < 1:
        findings.append(Finding(RULE, REGISTRY, "`release` is not a positive integer"))
    declared = set()
    for route in spec.get("routes") or []:
        key = (str(route.get("method", "")).upper(), route.get("path", ""))
        if key in declared:
            findings.append(Finding(RULE, f"{REGISTRY}#{key[0]} {key[1]}", "route is listed twice"))
        declared.add(key)
        if route.get("function") not in FUNCTIONS:
            findings.append(Finding(RULE, f"{REGISTRY}#{key[0]} {key[1]}", f"served by unknown function {route.get('function')!r}"))
    served = {(str(r.get("method", "")).upper(), r.get("path", "")) for r in spec.get("routes") or [] if r.get("function") == FUNCTION}
    tree = source.tree(repo / HANDLERS)
    handled = handler_routes(tree) if tree is not None else set()
    for method, path in sorted(served - handled):
        findings.append(Finding(RULE, f"{REGISTRY}#{method} {path}", f"route has no handler in {HANDLERS}"))
    for method, path in sorted(handled - served):
        findings.append(Finding(RULE, f"{HANDLERS}#{method} {path}", f"handler has no route in {REGISTRY}"))
    return findings
