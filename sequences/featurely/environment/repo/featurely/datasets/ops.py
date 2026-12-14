"""Saving, reproducing and comparing datasets (ADR 0010).

    save(cfg, name, labels, refs, owner, note=None, fmt="parquet")
        builds the training set under the builder rule in use, writes it to
        $FEATURELY_HOME/train/<name>.<fmt>, and records its spec (featurely.datasets.store)
    reproduce(cfg, name, out=None) -> Reproduction
        rebuilds the set from its spec, under the rule and pins it was built with, and compares the
        content hash; the label file must still be the one it was built from
    diff(cfg, a, b) -> list[str]
        how two specs differ, and, when both rebuild, how many rows and cells differ

A saved dataset is evidence for a model: it is never replaced or deleted here. A dataset whose label
file is gone or changed cannot be reproduced, and reproduce says which.
"""

from __future__ import annotations

import dataclasses
import shutil
import tempfile
from pathlib import Path

from featurely import clock, registry
from featurely.datasets import store
from featurely.errors import UsageError
from featurely.training import build as builder


@dataclasses.dataclass
class Reproduction:
    name: str
    ok: bool
    rule: str
    rows: int
    expected_sha256: str
    actual_sha256: str | None
    problem: str | None = None
    out: str | None = None

    def lines(self) -> list[str]:
        head = f"dataset {self.name} (rule {self.rule}, {self.rows} rows): "
        if self.problem:
            return [head + f"NOT REPRODUCED: {self.problem}"]
        if self.ok:
            return [head + f"reproduced, content sha256 {self.actual_sha256[:12]}"]
        return [head + f"MISMATCH: content sha256 {self.actual_sha256[:12]}, saved {self.expected_sha256[:12]}"]


def _labels_relative(cfg, labels) -> tuple[Path, str]:
    path = Path(labels)
    if not path.is_absolute():
        candidate = cfg.home / path
        path = candidate if candidate.is_file() else Path.cwd() / path
    path = path.resolve()
    if not path.is_file():
        raise UsageError(f"no label file {labels!r}")
    try:
        relative = path.relative_to(cfg.home.resolve()).as_posix()
    except ValueError:
        raise UsageError(f"{path}: a saved dataset's label file must be under $FEATURELY_HOME "
                         "(Growth's drops are in $FEATURELY_HOME/labels/), so that it can be found again") from None
    return path, relative


def save(cfg, name: str, labels: str, refs: list[str], owner: str, note: str | None = None,
         fmt: str = "parquet") -> dict:
    store.check_name(name)
    if not owner:
        raise UsageError("--owner is required: who answers for this dataset")
    reg = registry.load(cfg.repo)
    for ref in refs:
        reg.version(ref)
    path, relative = _labels_relative(cfg, labels)
    out = cfg.train_dir / f"{name}.{fmt}"
    if out.exists():
        raise UsageError(f"{out} exists; saved datasets are never replaced")
    built = builder.build(cfg, str(path), refs, str(out), fmt, quiet=True, with_content=True, pin=True)
    spec = store.Spec(name=name, saved_at=clock.to_naive_utc(clock.now()), owner=owner, note=note,
                      labels_path=relative, labels_sha256=store.file_sha256(path), refs=tuple(refs),
                      rule=built["rule"], pins=built["pins"], format=fmt, rows=built["rows"],
                      content_sha256=store.content_hash(built["content"]))
    try:
        store.insert(cfg, spec)
    except Exception:
        out.unlink(missing_ok=True)
        raise
    print(f"[dataset] saved {name}: {spec.rows} rows x {len(refs)} ref(s), rule {spec.rule}, "
          f"content {spec.content_sha256[:12]} -> {out}", flush=True)
    return spec.as_dict()


def rebuild(cfg, spec: store.Spec, out: Path) -> tuple[str | None, str | None, int]:
    """Rebuild a spec into `out`: (content sha256 or None, a problem or None, rows)."""
    labels = cfg.home / spec.labels_path
    if not labels.is_file():
        return None, f"its label file {spec.labels_path} is gone", 0
    if store.file_sha256(labels) != spec.labels_sha256:
        return None, f"its label file {spec.labels_path} changed since the dataset was saved", 0
    try:
        built = builder.build(cfg, str(labels), list(spec.refs), str(out), spec.format, rule=spec.rule,
                              pins=spec.pins, quiet=True, with_content=True)
    except UsageError as exc:
        return None, str(exc), 0
    return store.content_hash(built["content"]), None, built["rows"]


def reproduce(cfg, name: str, out: str | None = None) -> Reproduction:
    spec = store.get(cfg, name)
    work = Path(tempfile.mkdtemp(prefix="dataset-", dir=str(cfg.home)))
    try:
        target = Path(out) if out else work / f"{name}.{spec.format}"
        actual, problem, rows = rebuild(cfg, spec, target)
    finally:
        if not out:
            shutil.rmtree(work, ignore_errors=True)
    return Reproduction(name=name, ok=problem is None and actual == spec.content_sha256, rule=spec.rule,
                        rows=rows or spec.rows, expected_sha256=spec.content_sha256, actual_sha256=actual,
                        problem=problem, out=out)


def diff(cfg, a: str, b: str) -> list[str]:
    left, right = store.get(cfg, a), store.get(cfg, b)
    out = []
    for field in ("labels_path", "labels_sha256", "refs", "rule", "pins", "format", "rows", "content_sha256"):
        x, y = getattr(left, field), getattr(right, field)
        if x != y:
            out.append(f"{field}: {a} {x!r}, {b} {y!r}")
    shared = [r for r in left.refs if r in right.refs]
    if left.labels_sha256 == right.labels_sha256 and shared:
        work = Path(tempfile.mkdtemp(prefix="dataset-diff-", dir=str(cfg.home)))
        try:
            rows = {}
            for spec in (left, right):
                labels = cfg.home / spec.labels_path
                built = builder.build(cfg, str(labels), shared, str(work / f"{spec.name}.csv"), "csv",
                                      rule=spec.rule, pins={k: v for k, v in spec.pins.items() if k in shared},
                                      quiet=True, with_content=True)
                rows[spec.name] = built["content"]
            cells = sum(1 for r1, r2 in zip(rows[a], rows[b]) for x, y in zip(r1, r2) if x != y)
            changed = sum(1 for r1, r2 in zip(rows[a], rows[b]) if r1 != r2)
            out.append(f"same labels, {len(shared)} shared ref(s): {changed} of {len(rows[a])} row(s) differ, "
                       f"{cells} cell(s)")
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return out or [f"{a} and {b} have the same spec"]
