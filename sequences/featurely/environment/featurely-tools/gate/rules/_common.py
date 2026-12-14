# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""What the rules share: the system's source files, feature SQL, the registry and the lock as the
tool reads them, and the values only the store's code can compute (slots, encoder outputs, codec
tags, the SQL contract), from one child process per gate run (featctl/child.py)."""

from __future__ import annotations

import ast
import io
import re
import tokenize
from pathlib import Path

import yaml

from featctl import child, lock
from featctl.context import Context

# The system's code (the tool's own files are not checked by the house rules).
SYSTEM_DIRS = ("featurely", "consumers", "legacy", "tools")
TOOL_FILES = ("featurely/stream/api.py",)
PROBE_DAY = "20260302"

_state: dict = {}


def configure(repo: Path, context: Context | None) -> None:
    _state.clear()
    _state["repo"] = Path(repo)
    _state["context"] = context or Context(Path(repo))


def rel(repo: Path, path: Path) -> str:
    return path.relative_to(repo).as_posix()


# --- source files --------------------------------------------------------------------------------

def python_files(repo: Path, dirs=SYSTEM_DIRS, exclude=()) -> list[tuple[str, str, ast.AST | None]]:
    """(path, text, syntax tree or None) of the system's Python files under `dirs`."""
    key = ("py", tuple(dirs), tuple(exclude))
    if key not in _state:
        out = []
        for directory in dirs:
            for path in sorted((repo / directory).rglob("*.py")):
                name = rel(repo, path)
                if name in exclude or name in TOOL_FILES or "__pycache__" in path.parts:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                try:
                    tree = ast.parse(text)
                except SyntaxError:
                    tree = None
                out.append((name, text, tree))
        _state[key] = out
    return _state[key]


def code_lines(text: str) -> list[tuple[int, str]]:
    """(line number, line) of Python source with comments removed."""
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError):
        return list(enumerate(text.splitlines(), start=1))
    lines = text.splitlines()
    for token in tokens:
        if token.type == tokenize.COMMENT:
            row, col = token.start
            lines[row - 1] = lines[row - 1][:col]
    return list(enumerate(lines, start=1))


def sql_files(repo: Path) -> list[tuple[str, str]]:
    """(path, text) of every feature SQL file, features/<name>/v<k>.sql."""
    return [(rel(repo, p), p.read_text(encoding="utf-8", errors="replace"))
            for p in sorted((repo / "features").rglob("*.sql"))]


def sql_code(text: str) -> list[tuple[int, str]]:
    """(line number, line) of SQL with comments and string literals blanked out."""
    out, in_block = [], False
    for number, line in enumerate(text.splitlines(), start=1):
        result, i = [], 0
        while i < len(line):
            if in_block:
                end = line.find("*/", i)
                if end < 0:
                    i = len(line)
                    continue
                in_block, i = False, end + 2
            elif line.startswith("--", i):
                break
            elif line.startswith("/*", i):
                in_block, i = True, i + 2
            elif line[i] == "'":
                end = line.find("'", i + 1)
                result.append("''")
                i = len(line) if end < 0 else end + 1
            else:
                result.append(line[i])
                i += 1
        out.append((number, "".join(result)))
    return out


def yaml_lines(text: str) -> list[tuple[int, str]]:
    """(line number, line) of YAML with comments removed."""
    out = []
    for number, line in enumerate(text.splitlines(), start=1):
        out.append((number, re.split(r"(?:^|\s)#", line, maxsplit=1)[0]))
    return out


# --- the registry, the lock and the vectors --------------------------------------------------------

def registry(repo: Path):
    if "registry" not in _state:
        _state["registry"] = lock.read_registry(repo)
    return _state["registry"]


def registry_file(repo: Path, name: str) -> dict:
    key = ("yaml", name)
    if key not in _state:
        try:
            _state[key] = yaml.safe_load((repo / "registry" / name).read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            _state[key] = None
    return _state[key]


def online_specs(repo: Path) -> dict:
    specs, _ = registry(repo)
    return {ref: s for ref, s in specs.items() if s.online}


# --- values only the store's code can compute ---------------------------------------------------------

def system(repo: Path) -> dict:
    """One child process for the whole gate run; {"error": ...} when the store's code cannot run."""
    if "system" not in _state:
        specs, _ = registry(repo)
        vectors = registry_file(repo, "key_vectors.yaml") or {}
        kinds = ("online_key", "bucket_key", "decode_key", "slot", "codec")
        request = {
            "key_format": True,
            "slots": {ref: s.slot_request() for ref, s in specs.items()},
            "keys": {ref: {"view": s.view, "version": s.version, "mode": s.mode}
                     for ref, s in online_specs(repo).items()},
            "probe_ids": [str(p) for p in (vectors.get("probe_ids") or []) if isinstance(p, (str, int))],
            "vectors": {k: [v if isinstance(v, dict) else {} for v in (vectors.get(k) or [])] for k in kinds},
            "codec": sorted({str(s.spec.get("dtype")) for s in specs.values()}),
            "sql": {ref: str(s.sql) for ref, s in specs.items()
                    if s.sql and (repo / str(s.sql)).is_file()},
        }
        try:
            _state["system"] = child.probe(_state["context"], request)
        except child.ChildFailed as exc:
            _state["system"] = {"error": f"the store's code could not be run ({exc}; its output is above)"}
    return _state["system"]
