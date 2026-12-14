"""The project as a graph, read from dbt's manifest: what each node is, what it reads, what reads it, and
which tests, exposures and exports hang off it. `dh lineage`, `dh explain`, `dh audit` and `dh test` read
the project through this module (ADR 0014).

The manifest is dbt's (`$DH_WORK/target/manifest.json`). `load()` runs `dbt parse` first when the manifest
is missing or older than any file dbt reads (models, macros, tests, seeds' YAML, analyses,
dbt_project.yml), so the graph is the working tree's, not the last build's. Parsing touches no warehouse.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import REPO, dbt, work

# The layers of ADR 0001, by path (the same patterns ducklint's H1-layer checks).
LAYERS = [
    ("staging", re.compile(r"^models/staging/(?P<v>[a-z0-9_]+)/stg_(?P=v)__[a-z0-9_]+\.sql$")),
    ("intermediate", re.compile(r"^models/intermediate/int_[a-z0-9_]+__[a-z0-9_]+\.sql$")),
    ("core", re.compile(r"^models/marts/core/(dim|fct)_[a-z0-9_]+\.sql$")),
    ("marts", re.compile(r"^models/marts/(?P<a>[a-z0-9_]+)/mart_(?P=a)__[a-z0-9_]+\.sql$")),
    ("metrics", re.compile(r"^models/metrics/mtr_[a-z0-9_]+\.sql$")),
    ("legacy", re.compile(r"^models/legacy/[a-z0-9_]+\.sql$")),
]
# What dbt reads: a file under these, newer than the manifest, means the manifest is stale.
WATCHED = ("models", "macros", "tests", "seeds", "analyses")
WATCHED_SUFFIXES = (".sql", ".yml", ".yaml", ".md")
# The resource types the lineage walks (tests and unit tests hang off it instead).
GRAPH_TYPES = ("model", "seed", "source", "exposure", "snapshot")
HOUSE_TESTS = {"dh_grain": "grain (ADR 0003)", "dh_no_overlap": "periods (ADR 0006)",
               "dh_close_reconciles": "the close (ADR 0005)"}


class Missing(Exception):
    """No node of that name, or no manifest."""


@dataclass(frozen=True)
class ExportUse:
    """One model an export writes: `label` is `<export>` or `<export>.<section>`."""

    label: str
    model: str
    spec: str
    columns: tuple[str, ...]


def layer_of(path: str) -> str | None:
    for name, rx in LAYERS:
        if rx.match(path or ""):
            return name
    return None


def area_of(path: str) -> str | None:
    """The mart area of a model under models/marts/<area>/ (core included)."""
    match = re.match(r"^models/marts/([a-z0-9_]+)/", path or "")
    return match.group(1) if match else None


def manifest_path() -> Path:
    return work() / "target" / "manifest.json"


def stale(manifest: Path, repo: Path = REPO) -> bool:
    """True when the manifest is missing or a file dbt reads changed after it was written."""
    if not manifest.is_file():
        return True
    written = manifest.stat().st_mtime
    candidates = [repo / "dbt_project.yml"]
    for folder in WATCHED:
        base = repo / folder
        if base.is_dir():
            candidates += [p for p in base.rglob("*") if p.suffix in WATCHED_SUFFIXES]
    return any(p.is_file() and p.stat().st_mtime > written for p in candidates)


def load(parse: bool = True, repo: Path = REPO) -> "Graph":
    """The working tree's graph: parse first if the manifest is stale (and `parse` allows it)."""
    path = manifest_path()
    if parse and stale(path, repo):
        print("dh: the manifest is older than the project; running dbt parse", flush=True)
        if dbt("parse", quiet=True) != 0:
            raise Missing("dbt parse failed: the project does not parse (bin/ducklint check says where)")
    if not path.is_file():
        raise Missing(f"no manifest at {path}: run bin/dh build (or let dh parse)")
    return Graph(json.loads(path.read_text()), repo)


class Graph:
    def __init__(self, manifest: dict, repo: Path = REPO):
        self.manifest = manifest
        self.repo = repo
        self.nodes: dict[str, dict] = dict(manifest.get("nodes", {}))
        self.nodes.update(manifest.get("sources", {}))
        self.nodes.update(manifest.get("exposures", {}))
        self.unit_tests: dict[str, dict] = dict(manifest.get("unit_tests", {}))
        self.parent_map: dict[str, list[str]] = manifest.get("parent_map") or self._parents_from_nodes()
        self.child_map: dict[str, list[str]] = manifest.get("child_map") or self._children_from(self.parent_map)
        self._exports: list[ExportUse] | None = None

    # -- building the maps when a manifest carries none (tests write small manifests by hand) --

    def _parents_from_nodes(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for uid, node in {**self.nodes, **self.unit_tests}.items():
            out[uid] = sorted(set((node.get("depends_on") or {}).get("nodes", [])))
        return out

    @staticmethod
    def _children_from(parents: dict[str, list[str]]) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {uid: [] for uid in parents}
        for uid, ps in parents.items():
            for parent in ps:
                out.setdefault(parent, []).append(uid)
        return {uid: sorted(set(cs)) for uid, cs in out.items()}

    # -- naming --

    def kind(self, uid: str) -> str:
        if uid in self.unit_tests:
            return "unit_test"
        node = self.nodes.get(uid) or {}
        return node.get("resource_type") or uid.split(".", 1)[0]

    def name(self, uid: str) -> str:
        node = self.nodes.get(uid) or self.unit_tests.get(uid) or {}
        if self.kind(uid) == "source":
            return f"{node.get('source_name')}.{node.get('name')}"
        return node.get("name") or uid.rsplit(".", 1)[-1]

    def path(self, uid: str) -> str:
        node = self.nodes.get(uid) or self.unit_tests.get(uid) or {}
        return node.get("original_file_path") or ""

    def yml(self, uid: str) -> str:
        node = self.nodes.get(uid) or {}
        patch = node.get("patch_path") or ""
        return patch.split("://", 1)[-1] if patch else ""

    def layer(self, uid: str) -> str:
        kind = self.kind(uid)
        if kind == "model":
            return layer_of(self.path(uid)) or "unlayered"
        return kind

    def where(self, uid: str) -> str:
        """A short place for a node: its layer, and its area for marts."""
        layer = self.layer(uid)
        if layer == "marts":
            return f"marts/{area_of(self.path(uid))}"
        return layer

    def config(self, uid: str) -> dict:
        return (self.nodes.get(uid) or {}).get("config") or {}

    def meta(self, uid: str) -> dict:
        node = self.nodes.get(uid) or {}
        return {**(node.get("meta") or {}), **(self.config(uid).get("meta") or {})}

    def find(self, text: str) -> str:
        """The unique id of a model, seed, source (`<source>.<table>`), exposure or snapshot named `text`;
        a unique id is accepted as it is."""
        if text in self.nodes or text in self.unit_tests:
            return text
        hits = [uid for uid in self.nodes if self.kind(uid) in GRAPH_TYPES and self.name(uid) == text]
        if not hits and text.endswith(".sql"):
            hits = [uid for uid in self.nodes if self.path(uid) == text or self.path(uid).endswith("/" + text)]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            kinds = ", ".join(sorted(self.kind(h) for h in hits))
            raise Missing(f"{text!r} names more than one node ({kinds}); give the unique id")
        near = self.suggest(text)
        raise Missing(f"no model, seed, source or exposure named {text!r}" + (f"; did you mean {', '.join(near)}?" if near else ""))

    def suggest(self, text: str, n: int = 5) -> list[str]:
        words = [w for w in re.split(r"[_.]+", text.lower()) if len(w) > 2]
        scored = []
        for uid in self.nodes:
            if self.kind(uid) not in GRAPH_TYPES:
                continue
            name = self.name(uid)
            score = sum(1 for w in words if w in name)
            if score:
                scored.append((-score, len(name), name))
        return [name for _, _, name in sorted(scored)[:n]]

    # -- edges --

    def parents(self, uid: str) -> list[str]:
        return [p for p in self.parent_map.get(uid, []) if self.kind(p) in GRAPH_TYPES]

    def children(self, uid: str) -> list[str]:
        return [c for c in self.child_map.get(uid, []) if self.kind(c) in GRAPH_TYPES]

    def walk(self, uid: str, down: bool, depth: int | None = None) -> list[tuple[int, str, str]]:
        """Breadth first from `uid`: (distance, node, the node it was reached from), each node once at its
        shortest distance. `depth` None walks to the end."""
        step = self.children if down else self.parents
        seen = {uid}
        frontier = [uid]
        out: list[tuple[int, str, str]] = []
        distance = 0
        while frontier and (depth is None or distance < depth):
            distance += 1
            nxt = []
            for here in frontier:
                for other in sorted(step(here), key=self.name):
                    if other in seen:
                        continue
                    seen.add(other)
                    out.append((distance, other, here))
                    nxt.append(other)
            frontier = nxt
        return out

    # -- what hangs off a node --

    def tests_of(self, uid: str) -> list[str]:
        """Data tests attached to `uid` (generic tests on it or its columns) or reading it (singular)."""
        out = []
        for test in self.child_map.get(uid, []):
            if self.kind(test) == "test":
                out.append(test)
        return sorted(out, key=lambda t: self.name(t))

    def unit_tests_of(self, uid: str) -> list[str]:
        name = self.name(uid)
        out = [u for u, node in self.unit_tests.items()
               if node.get("model") == name or uid in (node.get("depends_on") or {}).get("nodes", [])]
        return sorted(out, key=lambda t: self.name(t))

    def test_name(self, uid: str) -> str:
        """A generic test's macro name (dh_grain, not_null, ...), or 'singular'."""
        node = self.nodes.get(uid) or {}
        meta = node.get("test_metadata") or {}
        return meta.get("name") or "singular"

    def exposures_of(self, uid: str) -> list[str]:
        return [c for c in self.child_map.get(uid, []) if self.kind(c) == "exposure"]

    def exports(self) -> list[ExportUse]:
        """Every model an export spec writes (exports/*.yml, ADR 0013), read from the specs directly."""
        if self._exports is not None:
            return self._exports
        out: list[ExportUse] = []
        for spec_path in sorted((self.repo / "exports").glob("*.yml")):
            try:
                spec = yaml.safe_load(spec_path.read_text()) or {}
            except yaml.YAMLError:
                continue
            if not isinstance(spec, dict):
                continue
            rel = str(spec_path.relative_to(self.repo))
            name = str(spec.get("name") or spec_path.stem)
            entries = [(name, spec)] if spec.get("model") else [
                (f"{name}.{s.get('name')}", s) for s in spec.get("sections") or [] if isinstance(s, dict)]
            for label, entry in entries:
                columns = entry.get("columns") or []
                names = tuple(columns) if isinstance(columns, (list, dict)) else ()
                if entry.get("model"):
                    out.append(ExportUse(label, str(entry["model"]), rel, tuple(str(c) for c in names)))
        self._exports = out
        return out

    def exports_of(self, uid: str) -> list[ExportUse]:
        name = self.name(uid)
        return [e for e in self.exports() if e.model == name]

    def models(self) -> list[str]:
        return sorted((u for u in self.nodes if self.kind(u) == "model"), key=self.name)

    def raw(self, uid: str) -> str:
        node = self.nodes.get(uid) or {}
        if node.get("raw_code"):
            return node["raw_code"]
        path = self.repo / self.path(uid)
        return path.read_text() if self.path(uid) and path.is_file() else ""

    def mentions(self, uid: str, column: str) -> list[int]:
        """The lines of `uid`'s SQL that name `column` as a word (comments left out)."""
        rx = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(column)}(?![A-Za-z0-9_])")
        hits = []
        for number, line in enumerate(self.raw(uid).splitlines(), start=1):
            code = line.split("--", 1)[0]
            if rx.search(code):
                hits.append(number)
        return hits

    def columns(self, uid: str) -> dict[str, dict]:
        return (self.nodes.get(uid) or {}).get("columns") or {}
