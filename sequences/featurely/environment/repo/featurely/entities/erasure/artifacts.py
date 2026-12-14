"""Erasure in the files the store and its jobs write under $FEATURELY_HOME (ADR 0012).

    exports/    the nightly customer feature CSV (one row per account)
    scores/     consumers' scores, JSON lines with a customer_id
    reports/    consumers' reports, CSV with a customer_id column
    labels/     Growth's label drops, CSV with a customer_id column
    train/      training sets (CSV or Parquet) with a customer_id column

A line (or row) is the customer's when its customer_id is the id, exactly. Every other line is kept
byte for byte (Parquet: row for row), so a report a team diffs night against night changes only by
the customer's lines. A file with no customer_id column is not the store's to judge and is left
alone. An account row is keyed by its owner: erasing a member leaves its owner's row, whose counts
may have folded the member's in that night; the next night's files no longer do.
"""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
from pathlib import Path

from featurely.entities.erasure.found import Found
from featurely.offline import db

DIRS = ("exports", "scores", "reports", "labels", "train")
COLUMN = "customer_id"


def files(home: Path):
    """(path relative to home, path) of every artifact file, in a stable order."""
    for name in DIRS:
        top = Path(home) / name
        if not top.is_dir():
            continue
        for path in sorted(p for p in top.rglob("*") if p.is_file()):
            if path.suffix in (".csv", ".jsonl", ".parquet"):
                yield path.relative_to(home).as_posix(), path


def _present(text: str, ids: set[str], quoted) -> bool:
    return any(entity_id in text or quoted(entity_id) in text for entity_id in ids)


def _csv_split(path: Path, ids: set[str]) -> tuple[list[str], dict[str, int]] | None:
    text = path.read_text(encoding="utf-8")
    if not _present(text, ids, lambda i: i.replace('"', '""')):
        return None
    lines = text.splitlines(keepends=True)
    if not lines:
        return None
    header = next(csv.reader([lines[0]]))
    if COLUMN not in header:
        return None
    column, keep, removed = header.index(COLUMN), [lines[0]], {}
    for line in lines[1:]:
        row = next(csv.reader(io.StringIO(line)), [])
        if len(row) > column and row[column] in ids:
            removed[row[column]] = removed.get(row[column], 0) + 1
        else:
            keep.append(line)
    return keep, removed


def _jsonl_split(path: Path, ids: set[str]) -> tuple[list[str], dict[str, int]] | None:
    text = path.read_text(encoding="utf-8")
    if not _present(text, ids, lambda i: json.dumps(i)[1:-1]):
        return None
    keep, removed = [], {}
    for line in text.splitlines(keepends=True):
        if line.strip():
            row = json.loads(line)
            customer = row.get(COLUMN) if isinstance(row, dict) else None
            if customer in ids:
                removed[customer] = removed.get(customer, 0) + 1
                continue
        keep.append(line)
    return keep, removed


def _literal(value) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _parquet_counts(cfg, path: Path, ids: set[str]) -> dict[str, int]:
    con = db.connect(cfg, database=":memory:")
    try:
        names = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({_literal(path)})").fetchall()]
        if COLUMN not in names:
            return {}
        wanted = ", ".join(_literal(i) for i in sorted(ids))
        rows = con.execute(f"SELECT {COLUMN}, count(*) FROM read_parquet({_literal(path)}) "
                           f"WHERE {COLUMN} IN ({wanted}) GROUP BY 1").fetchall()
        return {customer: int(n) for customer, n in rows}
    finally:
        con.close()


def _parquet_rewrite(cfg, path: Path, ids: set[str]) -> None:
    partial = path.with_name(path.name + ".erasing")
    wanted = ", ".join(_literal(i) for i in sorted(ids))
    con = db.connect(cfg, database=":memory:")
    try:
        con.execute(f"CREATE TEMP TABLE kept AS SELECT * FROM read_parquet({_literal(path)}) "
                    f"WHERE {COLUMN} IS NULL OR {COLUMN} NOT IN ({wanted})")
        con.execute(f"COPY kept TO {_literal(partial)} (FORMAT parquet)")
    finally:
        con.close()
    shutil.copymode(path, partial)
    os.replace(partial, path)


def _rewrite(path: Path, keep: list[str]) -> None:
    partial = path.with_name(path.name + ".erasing")
    with open(partial, "w", encoding="utf-8", newline="") as handle:
        handle.writelines(keep)
    shutil.copymode(path, partial)
    os.replace(partial, path)


def _each(cfg, ids, write: bool) -> dict[str, list[Found]]:
    ids = set(ids)
    out: dict[str, list[Found]] = {entity_id: [] for entity_id in ids}
    for name, path in files(cfg.home):
        if path.suffix == ".parquet":
            counts = _parquet_counts(cfg, path, ids)
            if counts and write:
                _parquet_rewrite(cfg, path, set(counts))
        else:
            split = (_csv_split if path.suffix == ".csv" else _jsonl_split)(path, ids)
            counts = split[1] if split else {}
            if counts and write:
                _rewrite(path, split[0])
        for entity_id, n in sorted(counts.items()):
            out[entity_id].append(Found("artifacts", name, n))
    return out


def scan_many(cfg, ids) -> dict[str, list[Found]]:
    """Per id, the artifact files that hold its lines: one pass over the files for any number of ids."""
    return _each(cfg, ids, write=False)


def remove_many(cfg, ids) -> dict[str, list[Found]]:
    return _each(cfg, ids, write=True)


def scan(cfg, entity_id: str) -> list[Found]:
    return scan_many(cfg, {entity_id})[entity_id]


def remove(cfg, entity_id: str) -> list[Found]:
    return remove_many(cfg, {entity_id})[entity_id]
