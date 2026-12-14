# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""The registry as the tool reads it, definition hashes, and registry/registry.lock (ADR 0001).

A published version's lock entry records its definition hash (`sha256`: its canonical registry
definition, its SQL file and, for a streaming version, its handler module) and its slot (where it
lives in the online store), with `published_at`. A change to a published version that keeps its
meaning is an amendment, appended to the entry's `amendments` with `featctl publish REF --amend
REASON`; the latest record is authoritative and the history is append-only. A change of meaning is
a new version.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from pathlib import Path

import yaml

LOCK_PATH = "registry/registry.lock"
FEATURES_DIR = "registry/features"
REF = re.compile(r"^([a-z][a-z0-9_]*)@([1-9][0-9]*)$")
HASHED = ("dtype", "mode", "window", "online", "ttl", "missing_value_policy", "fill_value", "sql", "stream")
LOCKED_STATUSES = ("published", "deprecated")


@dataclasses.dataclass
class Spec:
    name: str
    version: int
    feature: dict
    spec: dict
    path: str

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"

    @property
    def where(self) -> str:
        return f"{self.path}#v{self.version}"

    @property
    def status(self) -> str:
        return str(self.spec.get("status", ""))

    @property
    def mode(self) -> str:
        return str(self.spec.get("mode", ""))

    @property
    def online(self) -> bool:
        return self.spec.get("online") is True

    @property
    def view(self) -> str:
        return str(self.feature.get("view", ""))

    @property
    def sql(self) -> str | None:
        return self.spec.get("sql")

    @property
    def locked(self) -> bool:
        return self.status in LOCKED_STATUSES

    @property
    def handler_path(self) -> str:
        return f"featurely/stream/handlers/{self.name}_v{self.version}.py"

    def slot_request(self) -> dict:
        stream = self.spec.get("stream") if isinstance(self.spec.get("stream"), dict) else {}
        return {"name": self.name, "version": self.version, "view": self.view, "mode": self.mode,
                "online": self.online, "inputs": list(stream.get("inputs") or [])}


def read_registry(repo: Path) -> tuple[dict[str, Spec], list[tuple[str, str]]]:
    """Every feature version in registry/features/, by ref, and (where, problem) for files that
    cannot be read."""
    specs: dict[str, Spec] = {}
    problems: list[tuple[str, str]] = []
    for path in sorted((Path(repo) / FEATURES_DIR).glob("*.yaml")):
        rel = f"{FEATURES_DIR}/{path.name}"
        try:
            feature = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            problems.append((rel, f"not valid YAML: {str(exc).splitlines()[0]}"))
            continue
        if not isinstance(feature, dict) or not isinstance(feature.get("versions"), dict):
            problems.append((rel, "no versions"))
            continue
        for number, spec in feature["versions"].items():
            if not isinstance(number, int) or number < 1 or not isinstance(spec, dict):
                problems.append((rel, f"version {number!r} is not a positive integer with a mapping"))
                continue
            entry = Spec(name=path.stem, version=number, feature=feature, spec=spec, path=rel)
            specs[entry.ref] = entry
    return dict(sorted(specs.items())), problems


def canonical(spec: Spec) -> dict:
    out = {"name": spec.name, "version": spec.version, "entity": spec.feature.get("entity"),
           "view": spec.feature.get("view")}
    for field in HASHED:
        out[field] = spec.spec.get(field)
    return out


def definition_hash(repo: Path, spec: Spec) -> str:
    """sha256 of the version's canonical definition, its SQL file and, for a streaming version,
    its handler module (the files' bytes as they are in the repository)."""
    digest = hashlib.sha256(json.dumps(canonical(spec), sort_keys=True, separators=(",", ":"),
                                       default=str).encode())
    parts = []
    if spec.sql:
        parts.append(("sql", spec.sql))
    if spec.mode == "streaming":
        parts.append(("handler", spec.handler_path))
    for label, rel in parts:
        path = Path(repo) / str(rel)
        digest.update(b"\0" + label.encode() + b"\0" + (path.read_bytes() if path.is_file() else b"<missing>"))
    return digest.hexdigest()


def read_lock(repo: Path) -> dict:
    path = Path(repo) / LOCK_PATH
    if not path.is_file():
        return {"versions": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("versions", {})
    return data


def write_lock(repo: Path, data: dict) -> None:
    data = dict(data)
    data["versions"] = dict(sorted(data["versions"].items()))
    (Path(repo) / LOCK_PATH).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def latest(entry: dict) -> dict:
    """The authoritative record of a lock entry: its last amendment, or the entry itself."""
    amendments = entry.get("amendments") or []
    record = amendments[-1] if amendments else entry
    return {"sha256": record.get("sha256"), "slot": record.get("slot")}


def assess(repo: Path, specs: dict[str, Spec], slots: dict[str, object]) -> dict[str, str]:
    """ref -> why the version is refused, for every published (or deprecated) version whose
    definition or slot differs from the lock's latest record, or that has no lock entry."""
    entries = read_lock(repo)["versions"]
    refused = {}
    for ref, spec in specs.items():
        if not spec.locked:
            continue
        entry = entries.get(ref)
        if not entry:
            refused[ref] = "no entry in registry/registry.lock"
            continue
        record = latest(entry)
        if definition_hash(repo, spec) != record["sha256"]:
            refused[ref] = "definition differs from registry/registry.lock"
        elif slots.get(ref) != record["slot"]:
            refused[ref] = "slot differs from registry/registry.lock"
    return refused


def short(sha: str | None) -> str:
    return (sha or "none")[:8]


def slot_text(slot: dict | None, part: str) -> str:
    """`fl:customer_core:{entity} _ts`: one part of a slot, key and field."""
    if not isinstance(slot, dict) or part not in slot:
        return "none"
    key, field = slot[part]
    return f"{key} {field}"
