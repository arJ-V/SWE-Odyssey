"""Helpers shared by the gate's rules: configuration, source files, small AST utilities."""

from __future__ import annotations

import ast
import fnmatch
import re
from functools import lru_cache
from pathlib import Path

import yaml


@lru_cache(maxsize=None)
def config(repo: Path) -> dict:
    return yaml.safe_load((repo / "gate" / "config.yaml").read_text())


def python_files(repo: Path):
    """(repository-relative path, parsed module) for every Python file under the configured code roots."""
    out = []
    for root in config(repo)["code_roots"]:
        base = repo / root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            if path.suffix != ".py" and not (path.parent.name == "bin" and path.suffix == ""):
                continue
            relative = path.relative_to(repo).as_posix()
            try:
                out.append((relative, ast.parse(path.read_text(), filename=relative)))
            except (SyntaxError, UnicodeDecodeError):
                continue
    return out


def constant_str(node) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def string_elements(node) -> list[str] | None:
    """The string constants of a tuple, list or set literal (or the keys of a dict literal); None for anything else."""
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        items = [constant_str(element) for element in node.elts]
    elif isinstance(node, ast.Dict):
        items = [constant_str(key) for key in node.keys if key is not None]
    else:
        return None
    return [item for item in items if item is not None]


def identifiers(node) -> list[str]:
    """Every name, attribute name and string subscript key inside an expression."""
    found = []
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            found.append(child.id)
        elif isinstance(child, ast.Attribute):
            found.append(child.attr)
        elif isinstance(child, ast.Subscript) and constant_str(child.slice) is not None:
            found.append(child.slice.value)
    return found


def mentions(node, words) -> bool:
    """True when an identifier inside the expression contains one of `words` as a whole word (snake case)."""
    wanted = {word.lower() for word in words}
    return any(wanted & set(re.split(r"[^a-z0-9]+", identifier.lower())) for identifier in identifiers(node))


def call_name(node: ast.Call) -> str:
    """'events.publish' for events.publish(...), 'publish' for publish(...)."""
    func = node.func
    if isinstance(func, ast.Attribute):
        owner = func.value.id if isinstance(func.value, ast.Name) else ""
        return f"{owner}.{func.attr}" if owner else func.attr
    return func.id if isinstance(func, ast.Name) else ""


def matches(pattern: str, value: str) -> bool:
    """IAM-style wildcard match (case-insensitive for actions is the caller's business)."""
    return fnmatch.fnmatchcase(value, pattern)
