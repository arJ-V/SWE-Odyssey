"""Helpers shared by the rules: which files a rule looks at, and small AST conveniences."""

from __future__ import annotations

import ast
from pathlib import Path

CODE_DIRS = ("services", "common", "tools")


def python_files(repo: Path, directories: tuple[str, ...] = CODE_DIRS, with_tool: bool = True) -> list[Path]:
    files: list[Path] = []
    for name in directories:
        files += sorted(p for p in (repo / name).rglob("*.py") if "__pycache__" not in p.parts)
    if with_tool:
        files += sorted(p for p in (repo / "bin").glob("*") if p.is_file())
    return files


def tree(path: Path) -> ast.AST | None:
    try:
        return ast.parse(path.read_text())
    except (SyntaxError, UnicodeDecodeError):
        return None


def rel(repo: Path, path: Path, node: ast.AST | None = None) -> str:
    name = path.relative_to(repo).as_posix()
    return f"{name}:{node.lineno}" if node is not None and hasattr(node, "lineno") else name


def strings(node: ast.AST) -> list[str]:
    """Every string literal under `node`, docstrings left out."""
    docstrings = {id(n.body[0].value) for n in ast.walk(node)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
                  and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return [n.value for n in ast.walk(node)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]
