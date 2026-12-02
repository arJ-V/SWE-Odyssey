"""H1: every rendition kind is declared by a profile, and nothing renders a kind without one.

profiles/<kind>.yaml names the handler in the render function, the catalog field that holds the
rendition's key, the content type it is delivered with and its retention class. A kind listed in
profiles/retired.yaml is gone for good: it has no profile, no handler and no mention in code.
"""

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

import yaml

from gate.engine import Finding
from gate.rules import _scan

RULE = "H1-profiles"
REQUIRED = ("handler", "catalog_field", "content_type", "retention")
RETENTION_CLASSES = ("standard", "short", "legacy")
MEDIA_TYPES = ("video", "image", "audio")
HANDLERS = "services/render/handlers.py"
RETIRED = "retired"
SEARCHED = ("services", "common", "tools", "deploy", "statemachines", "iam", "bin")


def _runtime_parse(repo: Path):
    spec = importlib.util.spec_from_file_location("_gate_profiles", repo / "common" / "profiles.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.parse


def _handler_functions(repo: Path) -> set[str]:
    module = _scan.tree(repo / HANDLERS)
    if module is None:
        return set()
    return {node.name for node in module.body if isinstance(node, ast.FunctionDef)}


def check(repo: Path) -> list[Finding]:
    findings: list[Finding] = []
    functions = _handler_functions(repo)
    parse = _runtime_parse(repo)
    used_handlers: set[str] = set()
    fields: dict[str, str] = {}
    kinds: set[str] = set()
    retired: list[str] = []
    for path in sorted((repo / "profiles").glob("*.yaml")):
        where = _scan.rel(repo, path)
        try:
            document = yaml.safe_load(path.read_text())
        except yaml.YAMLError:
            findings.append(Finding(RULE, where, "is not valid YAML"))
            continue
        if path.stem == RETIRED:
            retired = [str(kind) for kind in (document or {}).get("retired") or []]
            continue
        if not isinstance(document, dict):
            findings.append(Finding(RULE, where, "is not a mapping"))
            continue
        kinds.add(path.stem)
        if document.get("kind", path.stem) != path.stem:
            findings.append(Finding(RULE, where, f"declares kind {document.get('kind')!r} but is named {path.stem}"))
        for name in REQUIRED:
            if not isinstance(document.get(name), str) or not document[name].strip():
                findings.append(Finding(RULE, where, f"has no {name}"))
        try:
            same = parse(path.read_text()) == document
        except Exception:  # noqa: BLE001 - the runtime reader refused the file
            same = False
        if not same:
            findings.append(Finding(RULE, where, "reads differently in the functions (common/profiles.py) than as YAML"))
        handler = document.get("handler")
        if isinstance(handler, str):
            used_handlers.add(handler)
            if handler not in functions:
                findings.append(Finding(RULE, where, f"names handler {handler}, which {HANDLERS} does not define"))
        field = document.get("catalog_field")
        if isinstance(field, str):
            if not field.endswith("_key"):
                findings.append(Finding(RULE, where, f"catalog_field {field} does not end in _key"))
            if field in fields:
                findings.append(Finding(RULE, where, f"shares catalog_field {field} with {fields[field]}"))
            fields[field] = where
        if document.get("retention") not in RETENTION_CLASSES and isinstance(document.get("retention"), str):
            findings.append(Finding(RULE, where, f"has unknown retention class {document['retention']!r}"))
        applies = document.get("applies_to")
        if not isinstance(applies, list) or not applies or any(m not in MEDIA_TYPES for m in applies):
            findings.append(Finding(RULE, where, "applies_to is not a list of media types"))
        if not isinstance(document.get("filename"), str) or "/" in str(document.get("filename")):
            findings.append(Finding(RULE, where, "has no filename"))
    for name in sorted(functions):
        if name.startswith("render_") and name not in used_handlers:
            findings.append(Finding(RULE, HANDLERS, f"handler {name} renders a kind that has no profile"))
    for kind in retired:
        if kind in kinds:
            findings.append(Finding(RULE, f"profiles/{kind}.yaml", f"{kind} is retired but still has a profile"))
        word = re.compile(rf"(?<![A-Za-z0-9]){re.escape(kind)}(?![A-Za-z0-9])")
        for directory in SEARCHED:
            for path in sorted((repo / directory).rglob("*")):
                if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
                    continue
                try:
                    text = path.read_text()
                except UnicodeDecodeError:
                    continue
                for number, line in enumerate(text.splitlines(), 1):
                    if word.search(line):
                        findings.append(Finding(RULE, f"{_scan.rel(repo, path)}:{number}",
                                                f"mentions {kind}, which is retired"))
                        break
    return findings
