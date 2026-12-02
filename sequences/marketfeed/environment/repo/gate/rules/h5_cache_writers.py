"""H5: price_cache is derived data with a short list of writers.

Only the projector and the data operations function may write the cache. In role policies
(iam/*.json), write actions on the price_cache table are allowed to mf-projector-role and
mf-dataops-role only; in code, only services/projector/ and services/dataops/ may call the
write helpers of common/cache.py or name the table for a write.
"""

import ast
import json
from pathlib import Path

from gate.engine import Finding

RULE = "H5-cache-writers"
TABLE_ARN_SUFFIX = "table/price_cache"
WRITERS = {"mf-projector-role", "mf-dataops-role"}
WRITE_ACTIONS = ("putitem", "updateitem", "deleteitem", "batchwriteitem", "transactwriteitems", "partiql")
CODE_WRITERS = ("services/projector/", "services/dataops/")
CACHE_WRITES = {"put", "delete", "table"}


def _as_list(value):
    return value if isinstance(value, list) else [value]


def _writes(action: str) -> bool:
    name = action.lower().split(":", 1)[-1]
    return action in ("*", "dynamodb:*") or any(name.startswith(prefix) for prefix in WRITE_ACTIONS)


def check(repo: Path) -> list[Finding]:
    findings = []
    for path in sorted((repo / "iam").glob("*.json")) if (repo / "iam").is_dir() else []:
        if path.stem in WRITERS:
            continue
        try:
            statements = _as_list(json.loads(path.read_text()).get("Statement", []))
        except ValueError:
            findings.append(Finding(RULE, f"iam/{path.name}", "is not JSON"))
            continue
        for statement in statements:
            if statement.get("Effect") != "Allow":
                continue
            resources = [str(r) for r in _as_list(statement.get("Resource", []))]
            if not any(r == "*" or r.endswith(TABLE_ARN_SUFFIX) or r.endswith("table/*") for r in resources):
                continue
            actions = [a for a in _as_list(statement.get("Action", [])) if _writes(str(a))]
            if actions:
                findings.append(Finding(RULE, f"iam/{path.name}#{statement.get('Sid', '?')}",
                                        f"allows {', '.join(actions)} on price_cache to a role that is not a cache writer"))
    services = repo / "services"
    for path in sorted(services.rglob("*.py")) if services.is_dir() else []:
        relative = path.relative_to(repo).as_posix()
        if relative.startswith(CODE_WRITERS) or "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text())
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
                    and node.func.value.id == "cache" and node.func.attr in CACHE_WRITES:
                findings.append(Finding(RULE, f"{relative}:{node.lineno}", f"calls cache.{node.func.attr}() outside the cache's writers"))
            if isinstance(node, ast.Attribute) and node.attr == "PRICE_CACHE":
                findings.append(Finding(RULE, f"{relative}:{node.lineno}", "names the price_cache table outside the cache's writers"))
    return findings
