"""Helpers the rules share: which files to read and how to look inside them without running them."""

from __future__ import annotations

import ast
import re
from pathlib import Path

CODE_ROOTS = ("services", "tenancy", "common", "tools", "bin")


def python_files(repo: Path, roots: tuple[str, ...] = CODE_ROOTS) -> list[Path]:
    files = []
    for root in roots:
        base = repo / root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            if path.suffix == ".py" or (root == "bin" and path.suffix == ""):
                files.append(path)
    return files


def rel(repo: Path, path: Path) -> str:
    return path.relative_to(repo).as_posix()


def code_lines(path: Path) -> list[tuple[int, str]]:
    """(line number, text) of every line that is not blank or a comment."""
    lines = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            lines.append((number, line))
    return lines


def calls(path: Path, pattern: str) -> list[tuple[int, str]]:
    """Lines of `path` where a method matching `pattern` is called (`.name(`)."""
    regex = re.compile(r"\.(" + pattern + r")\(")
    return [(number, match.group(1)) for number, line in code_lines(path) for match in regex.finditer(line)]


def parse(path: Path) -> ast.Module | None:
    try:
        return ast.parse(path.read_text())
    except SyntaxError:
        return None


def functions(path: Path) -> dict[str, ast.FunctionDef]:
    tree = parse(path)
    if tree is None:
        return {}
    return {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}


def string_literals(path: Path) -> list[tuple[int, str]]:
    """Every string literal that is not a docstring; an f-string's holes are written as {}."""
    tree = parse(path)
    if tree is None:
        return []
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docstrings.add(id(first.value))
    inside = set()
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = ""
            for part in node.values:
                inside.add(id(part))
                text += part.value if isinstance(part, ast.Constant) and isinstance(part.value, str) else "{}"
            found.append((node.lineno, text))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and id(node) not in docstrings and id(node) not in inside):
            found.append((node.lineno, node.value))
    return sorted(found)
