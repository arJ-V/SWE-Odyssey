"""H1: the module registry.

House modules live in modules/<name>/<version>/. A version is published with
`planectl module publish <name> <version>`, which records the sha256 of the directory's files in
modules/registry.lock. A published version never changes: a fix is a new version directory, a new
lock entry, and every caller moving its `source` (docs/adr/0001-module-registry.md,
docs/runbooks/module-release.md). `status: deprecated` marks a family that new code must not use.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

LOCK = "modules/registry.lock"
VERSION = re.compile(r"^v\d+\.\d+$")
NAME = re.compile(r"^[a-z][a-z0-9-]*$")
SKIP = (".terraform", "__pycache__", ".DS_Store")


class RegistryError(Exception):
    pass


def load(repo: Path) -> dict[tuple[str, str], dict]:
    path = repo / LOCK
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text())
    except ValueError as exc:
        raise RegistryError(f"{LOCK} is not valid JSON ({exc})") from exc
    return {(str(m.get("name")), str(m.get("version"))): m for m in doc.get("modules") or [] if isinstance(m, dict)}


def save(repo: Path, entries: dict[tuple[str, str], dict]) -> None:
    ordered = [entries[k] for k in sorted(entries, key=lambda k: (k[0], [int(x) for x in k[1][1:].split(".")]))]
    (repo / LOCK).write_text(json.dumps({"modules": ordered}, indent=2) + "\n")


def tree_hash(directory: Path) -> str:
    """sha256 over the directory's files: relative path and content hash of each, in path order."""
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        rel = path.relative_to(directory)
        if any(part in SKIP for part in rel.parts):
            continue
        digest.update(rel.as_posix().encode() + b"\0" + hashlib.sha256(path.read_bytes()).hexdigest().encode() + b"\n")
    return digest.hexdigest()


def publish(repo: Path, name: str, version: str) -> str:
    if not NAME.match(name) or not VERSION.match(version):
        raise RegistryError(f"module versions are named modules/<name>/v<major>.<minor>, not {name}/{version}")
    directory = repo / "modules" / name / version
    if not directory.is_dir():
        raise RegistryError(f"modules/{name}/{version} does not exist")
    entries = load(repo)
    digest = tree_hash(directory)
    current = entries.get((name, version))
    if current and current.get("sha256") == digest:
        return f"{name}/{version} is already published with this content ({digest[:12]})"
    if current:
        raise RegistryError(f"{name}/{version} is published with other content ({str(current.get('sha256'))[:12]}); "
                            f"published versions are immutable")
    entries[(name, version)] = {"name": name, "version": version, "sha256": digest, "status": "current"}
    save(repo, entries)
    return f"published {name}/{version} ({digest[:12]}) in {LOCK}"
