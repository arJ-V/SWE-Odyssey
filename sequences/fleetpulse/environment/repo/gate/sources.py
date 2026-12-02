"""Readers the rules share: the metric registry, literal tables in service code, alert rules."""

from __future__ import annotations

import ast
from pathlib import Path

import yaml

REGISTRY = "contracts/metrics.yaml"
AGGREGATIONS = ("avg", "min", "max", "sum", "last")


class Unreadable(Exception):
    """A file a rule needs is missing or cannot be parsed; the message says which and why."""


def registry(repo: Path) -> dict:
    path = repo / REGISTRY
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as exc:
        raise Unreadable(f"cannot be read: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("metrics"), dict):
        raise Unreadable("has no `metrics` mapping")
    data.setdefault("retired", {})
    if data["retired"] is None:
        data["retired"] = {}
    if not isinstance(data["retired"], dict):
        raise Unreadable("`retired` is not a mapping")
    return data


def literal(repo: Path, relative: str, name: str):
    """The value of the top-level assignment `name = <literal>` in a Python file."""
    path = repo / relative
    try:
        tree = ast.parse(path.read_text())
    except (OSError, SyntaxError) as exc:
        raise Unreadable(f"cannot be parsed: {exc}") from exc
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == name for t in targets) and node.value is not None:
            try:
                return ast.literal_eval(node.value)
            except ValueError as exc:
                raise Unreadable(f"{name} is not a literal") from exc
    raise Unreadable(f"has no table named {name}")


def alert_rules(repo: Path) -> list[tuple[str, object]]:
    """(repository-relative file, parsed content or the parse error) for every alerts/<name>.yaml."""
    rules = []
    for path in sorted((repo / "alerts").glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        try:
            rules.append((path.relative_to(repo).as_posix(), yaml.safe_load(path.read_text())))
        except yaml.YAMLError as exc:
            rules.append((path.relative_to(repo).as_posix(), exc))
    return rules


def python_files(repo: Path, *directories: str) -> list[Path]:
    files = []
    for directory in directories:
        base = repo / directory
        if base.is_file():
            files.append(base)
        elif base.is_dir():
            files += [p for p in sorted(base.rglob("*.py")) if "__pycache__" not in p.parts]
    return files
