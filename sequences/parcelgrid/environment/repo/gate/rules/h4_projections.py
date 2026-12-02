"""H4: every derived entity is a registered, rebuildable projection (docs/adr/0004-projections.md)."""

from __future__ import annotations

from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "H4-projections"
REGISTRY = "projections/registry.yaml"
KINDS = ("projection", "backfill")


def _missing(repo: Path, reference) -> str | None:
    if not isinstance(reference, str) or ":" not in reference:
        return f"{reference!r} is not a module:function reference"
    module, _, function = reference.partition(":")
    path = repo / (module.replace(".", "/") + ".py")
    if not module.startswith("projections.") or not path.is_file():
        return f"{reference} names a module that is not under projections/"
    if function not in source.functions_defined(path):
        return f"{reference} names a function that {source.rel(repo, path)} does not define"
    return None


def check(repo: Path) -> list[Finding]:
    registry, error = source.load_yaml(repo / REGISTRY)
    if error or not isinstance(registry, dict):
        return [Finding(RULE, REGISTRY, f"is not a YAML mapping{': ' + error if error else ''}")]
    findings = []
    entries = registry.get("projections") or {}
    classes = source.entities(repo)
    registered = set()
    for name, entry in entries.items():
        where = f"{REGISTRY}#{name}"
        entry = entry if isinstance(entry, dict) else {}
        kind = entry.get("kind")
        if kind not in KINDS:
            findings.append(Finding(RULE, where, f"has kind {kind!r}, not one of {', '.join(KINDS)}"))
            continue
        fields = ("handler", "rebuild") if kind == "projection" else ("rebuild",)
        for field in fields:
            problem = _missing(repo, entry.get(field))
            if problem:
                findings.append(Finding(RULE, where, f"{field}: {problem}"))
        if kind == "projection":
            entity = entry.get("entity")
            if entity not in classes:
                findings.append(Finding(RULE, where, f"entity {entity!r} is not a class in model/entities.py"))
            elif classes[entity]["kind"] != "derived":
                findings.append(Finding(RULE, where, f"entity {entity} is not of KIND derived"))
            registered.add(entity)
    for name, entity in classes.items():
        if entity["kind"] == "derived" and name not in registered:
            findings.append(Finding(RULE, f"model/entities.py:{entity['line']}", f"derived entity {name} is not registered in {REGISTRY}"))
    return findings
