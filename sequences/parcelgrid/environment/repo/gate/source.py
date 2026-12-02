"""What the rules need to know about the repository, read without importing or running any of it."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
from pathlib import Path

import yaml

# Directories whose files are packaged into every function (deploy/support.py SHARED_DIRS).
PACKAGED = ("common", "model", "schemas", "projections", "config")


def rel(repo: Path, path: Path) -> str:
    return path.relative_to(repo).as_posix()


def python_files(repo: Path, *roots: str) -> list[Path]:
    files: list[Path] = []
    for root in roots:
        base = repo / root
        if base.is_file():
            files.append(base)
        elif base.is_dir():
            files += [p for p in sorted(base.rglob("*.py")) if "__pycache__" not in p.parts]
    return files


def parse(path: Path) -> ast.AST | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError, OSError):
        return None


def load_yaml(path: Path):
    """(document, error text). A full YAML parser, so the gate can judge any file."""
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")), None
    except (yaml.YAMLError, OSError, UnicodeDecodeError) as exc:
        return None, " ".join(str(exc).split())[:160]


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        return None, str(exc)[:160]


def runtime_yaml(repo: Path):
    """The repository's own YAML reader (common/yamlite.py), loaded from the tree under check."""
    spec = importlib.util.spec_from_file_location("gate_yamlite", repo / "common" / "yamlite.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def entities(repo: Path) -> dict[str, dict]:
    """Entity classes of model/entities.py: name -> {"line", "kind", "entity", "keys": {attribute: template}}.

    An entity class is a class with at least one *_TEMPLATE constant; `keys` maps the key
    attribute (PK, SK, GSI1PK, ...) to its template.
    """
    tree = parse(repo / "model" / "entities.py")
    found: dict[str, dict] = {}
    for node in (tree.body if tree else []):
        if not isinstance(node, ast.ClassDef):
            continue
        constants = {}
        for statement in node.body:
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name) \
                    and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str):
                constants[statement.targets[0].id] = statement.value.value
        keys = {name[: -len("_TEMPLATE")]: value for name, value in constants.items() if name.endswith("_TEMPLATE")}
        if keys:
            found[node.name] = {"line": node.lineno, "kind": constants.get("KIND"), "entity": constants.get("ENTITY"), "keys": keys}
    return found


def grammar(template: str) -> str:
    """A key template as docs/keys.md writes it: `EVT#{occurred_at}#{seq:06d}` -> `EVT#<occurred_at>#<seq>`."""
    return re.sub(r"\{([A-Za-z_][A-Za-z0-9_]*)[^}]*\}", r"<\1>", template)


def documented_keys(repo: Path) -> dict[str, dict]:
    """Rows of the tables in docs/keys.md: entity -> {"line", "kind", "keys": {attribute: grammar}}.

    A table documents entities when its header has an `Entity` column; every other column whose
    name is a key attribute (PK, SK, GSI1PK, GSI1SK, ...) is read as that key's grammar.
    """
    path = repo / "docs" / "keys.md"
    rows: dict[str, dict] = {}
    header: list[str] | None = None
    if not path.is_file():
        return rows
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip().startswith("|"):
            header = None
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if all(set(cell) <= set("-: ") for cell in cells) or "Entity" not in header or len(cells) != len(header):
            continue
        row = dict(zip(header, (cell.strip("`") for cell in cells)))
        keys = {name: value for name, value in row.items() if re.fullmatch(r"(PK|SK|GSI\d+(PK|SK))", name) and value}
        rows[row["Entity"]] = {"line": number, "kind": (row.get("Kind") or "").lower(), "keys": keys}
    return rows


def schema_versions(repo: Path) -> dict[str, list[int]]:
    """Event types with a schema directory -> the versions they have a schema for."""
    versions: dict[str, list[int]] = {}
    base = repo / "schemas"
    for directory in sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []:
        found = sorted(int(m.group(1)) for m in (re.fullmatch(r"v(\d+)\.json", f.name) for f in directory.iterdir()) if m)
        versions[directory.name] = found
    return versions


def functions_defined(path: Path) -> set[str]:
    tree = parse(path)
    return {node.name for node in (tree.body if tree else []) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
