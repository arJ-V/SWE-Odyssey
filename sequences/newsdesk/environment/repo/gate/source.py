"""Reading the repository for the rules: Python sources as syntax trees, registries as data."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import yaml

CODE_DIRS = ("services", "common", "tools", "bin")


def python_files(repo: Path, *directories: str) -> list[Path]:
    files: list[Path] = []
    for directory in directories or CODE_DIRS:
        base = repo / directory
        if base.is_dir():
            files += [p for p in sorted(base.rglob("*")) if p.is_file() and "__pycache__" not in p.parts
                      and (p.suffix == ".py" or (directory == "bin" and p.suffix == ""))]
    return files


def tree(path: Path) -> ast.AST | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return None


def rel(repo: Path, path: Path) -> str:
    return path.relative_to(repo).as_posix()


def string_constants(node: ast.AST) -> list[tuple[str, int]]:
    """Every string literal in a tree, docstrings excluded, as (value, line)."""
    docstrings = set()
    for parent in ast.walk(node):
        if isinstance(parent, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and parent.body:
            first = parent.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docstrings.add(id(first.value))
    return [(n.value, n.lineno) for n in ast.walk(node)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]


def called_attributes(node: ast.AST) -> list[tuple[str, int]]:
    """Names of methods called as `something.name(...)`, as (name, line)."""
    return [(n.func.attr, n.lineno) for n in ast.walk(node)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]


def imported_modules(node: ast.AST) -> set[str]:
    modules: set[str] = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Import):
            modules |= {alias.name for alias in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            modules.add(n.module)
            modules |= {f"{n.module}.{alias.name}" for alias in n.names}
    return modules


def load_yaml(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))
