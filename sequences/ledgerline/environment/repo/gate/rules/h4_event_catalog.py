"""H4: the event catalog (docs/adr/0004-event-catalog.md).

- every detail-type the code publishes or parses is in contracts/events/catalog.yaml
- every schema file contracts/events/<detail-type>/v<N>.json is listed in the catalog with its
  SHA-256, and still has that digest (a published schema is frozen)
- versions run from 1 without gaps and `current` is the newest
- only common/events.py sends to EventBridge
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path

import yaml

from gate import lib
from gate.engine import Finding

RULE = "H4-event-catalog"
EVENT_CALLS = ("events.publish", "events.build", "events.parse", "events.current_version", "events.schema_for")


def _check_catalog(repo: Path, catalog_path: str) -> tuple[list[Finding], set[str]]:
    findings = []
    try:
        catalog = (yaml.safe_load((repo / catalog_path).read_text()) or {}).get("events") or {}
    except (OSError, yaml.YAMLError) as exc:
        return [Finding(RULE, catalog_path, f"cannot be read: {exc}")], set()
    root = (repo / catalog_path).parent
    on_disk = {p.name for p in root.iterdir() if p.is_dir()}
    for detail_type in sorted(on_disk - set(catalog)):
        findings.append(Finding(RULE, f"{root.relative_to(repo).as_posix()}/{detail_type}", "has schemas but no entry in the catalog"))
    for detail_type, entry in sorted(catalog.items()):
        where = f"{catalog_path}#{detail_type}"
        versions = (entry or {}).get("versions") or {}
        numbers = sorted(v for v in versions if isinstance(v, int))
        if not numbers or numbers != list(range(1, len(numbers) + 1)) or len(numbers) != len(versions):
            findings.append(Finding(RULE, where, "versions must be numbered 1, 2, ... without gaps"))
            continue
        if (entry or {}).get("current") != numbers[-1]:
            findings.append(Finding(RULE, where, f"current is {entry.get('current')!r} but the newest version is {numbers[-1]}"))
        directory = root / detail_type
        files = {int(m.group(1)): p for p in (directory.glob("v*.json") if directory.is_dir() else [])
                 if (m := re.fullmatch(r"v(\d+)\.json", p.name))}
        for number in sorted(set(files) - set(numbers)):
            findings.append(Finding(RULE, files[number].relative_to(repo).as_posix(), "schema file is not listed in the catalog"))
        for number in numbers:
            path = files.get(number)
            relative = f"{root.relative_to(repo).as_posix()}/{detail_type}/v{number}.json"
            if path is None:
                findings.append(Finding(RULE, relative, "listed in the catalog but the schema file does not exist"))
                continue
            data = path.read_bytes()
            try:
                if not isinstance(json.loads(data), dict):
                    raise ValueError("not a JSON object")
            except ValueError as exc:
                findings.append(Finding(RULE, relative, f"is not a JSON Schema document: {exc}"))
            recorded = (versions[number] or {}).get("sha256")
            if recorded != hashlib.sha256(data).hexdigest():
                findings.append(Finding(RULE, relative, "differs from the SHA-256 the catalog records for this published version"))
    return findings, set(catalog)


def check(repo: Path) -> list[Finding]:
    settings = lib.config(repo)["events"]
    findings, known = _check_catalog(repo, settings["catalog"])
    for relative, tree in lib.python_files(repo):
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = lib.call_name(node)
                if name in EVENT_CALLS and node.args and lib.constant_str(node.args[0]) is not None:
                    if node.args[0].value not in known:
                        findings.append(Finding(RULE, f"{relative}:{node.lineno}",
                                                f"uses detail-type {node.args[0].value!r}, which is not in the event catalog"))
                if name.endswith("put_events") and relative != settings["publisher"]:
                    findings.append(Finding(RULE, f"{relative}:{node.lineno}",
                                            f"sends to EventBridge directly instead of through {settings['publisher']}"))
            elif isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if key is not None and lib.constant_str(key) == "DetailType" and lib.constant_str(value) is not None \
                            and value.value not in known:
                        findings.append(Finding(RULE, f"{relative}:{node.lineno}",
                                                f"uses detail-type {value.value!r}, which is not in the event catalog"))
    return findings
