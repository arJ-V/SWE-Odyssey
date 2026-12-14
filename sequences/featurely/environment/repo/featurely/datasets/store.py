"""Saved datasets (ADR 0010): the spec of every training set a team trained a model on, in the offline
store's meta.datasets, so that it can be rebuilt to the same rows.

A spec records what the set was built from and how:

    name            unique; teams use <model>_<purpose> (churn_v4_train, basket_v1_eval)
    saved_at        the house clock when it was saved
    owner, note     who saved it, and why
    labels_path     the label file, relative to $FEATURELY_HOME (labels/churn_2026w05.csv)
    labels_sha256   the label file's bytes when the set was saved
    refs            the feature versions, in column order
    rule            the builder rule it was built under (featurely/training/rules.py)
    pins            what that rule read from the offline store (per rule; e.g. the run per version)
    format          parquet or csv
    rows            label rows
    content_sha256  content_hash() of the set's rows

content_hash() is over the rows themselves, not the file's bytes: a Parquet writer upgrade changes the
bytes, never the content. Values are written canonically (floats by repr, timestamps as ISO). The
label's own time is left out: it comes from the label file, whose bytes labels_sha256 pins, and how
the builder reads a file's offsets may be fixed later without changing what the model was given.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import math
import re

from featurely.errors import UsageError
from featurely.offline import db

NAME = re.compile(r"^[a-z][a-z0-9_]{2,62}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta.datasets (
    name            VARCHAR PRIMARY KEY,
    saved_at        TIMESTAMP NOT NULL,
    owner           VARCHAR NOT NULL,
    note            VARCHAR,
    labels_path     VARCHAR NOT NULL,
    labels_sha256   VARCHAR NOT NULL,
    refs            VARCHAR NOT NULL,   -- JSON list
    rule            VARCHAR NOT NULL,
    pins            VARCHAR NOT NULL,   -- JSON object
    format          VARCHAR NOT NULL,
    rows            BIGINT NOT NULL,
    content_sha256  VARCHAR NOT NULL
)
"""

COLUMNS = ("name", "saved_at", "owner", "note", "labels_path", "labels_sha256", "refs", "rule", "pins", "format",
           "rows", "content_sha256")


@dataclasses.dataclass(frozen=True)
class Spec:
    name: str
    saved_at: dt.datetime
    owner: str
    note: str | None
    labels_path: str
    labels_sha256: str
    refs: tuple[str, ...]
    rule: str
    pins: dict
    format: str
    rows: int
    content_sha256: str

    def as_dict(self) -> dict:
        out = dataclasses.asdict(self)
        out["saved_at"] = self.saved_at.strftime("%Y-%m-%dT%H:%M:%SZ")
        out["refs"] = list(self.refs)
        return out


def check_name(name: str) -> str:
    if not NAME.match(name or ""):
        raise UsageError(f"dataset name {name!r}: lower case letters, digits and _, 3-63 characters, "
                         "starting with a letter")
    return name


def _canonical(value):
    if value is None:
        return None
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        return repr(value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    if isinstance(value, (int, str, bool)):
        return value
    return str(value)


LABEL_TIME = 1   # a training set's columns: customer_id, label_time, label columns..., features...


def content_hash(rows) -> str:
    """sha256 of the rows, in order, written canonically, without the label's time."""
    digest = hashlib.sha256()
    for row in rows:
        kept = [v for i, v in enumerate(row) if i != LABEL_TIME]
        digest.update(json.dumps([_canonical(v) for v in kept], separators=(",", ":")).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def file_sha256(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure(con) -> None:
    con.execute(SCHEMA)


def _spec(row) -> Spec:
    values = dict(zip(COLUMNS, row))
    values["refs"] = tuple(json.loads(values["refs"]))
    values["pins"] = json.loads(values["pins"])
    return Spec(**values)


def get(cfg, name: str) -> Spec:
    con = db.connect(cfg, read_only=True)
    try:
        if not db.table_exists(con, "meta.datasets"):
            raise UsageError(f"no dataset {name!r}: no dataset has been saved in this store")
        row = con.execute(f"SELECT {', '.join(COLUMNS)} FROM meta.datasets WHERE name = ?", [name]).fetchone()
    finally:
        con.close()
    if row is None:
        raise UsageError(f"no dataset {name!r} (`featctl dataset list`)")
    return _spec(row)


def all_specs(cfg) -> list[Spec]:
    if not cfg.offline_path.is_file():
        return []
    con = db.connect(cfg, read_only=True)
    try:
        if not db.table_exists(con, "meta.datasets"):
            return []
        rows = con.execute(f"SELECT {', '.join(COLUMNS)} FROM meta.datasets ORDER BY saved_at, name").fetchall()
    finally:
        con.close()
    return [_spec(r) for r in rows]


def insert(cfg, spec: Spec) -> None:
    con = db.connect(cfg)
    try:
        ensure(con)
        if con.execute("SELECT count(*) FROM meta.datasets WHERE name = ?", [spec.name]).fetchone()[0]:
            raise UsageError(f"dataset {spec.name!r} exists; saved datasets are never replaced (pick a new name)")
        con.execute(f"INSERT INTO meta.datasets ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
                    [spec.name, spec.saved_at, spec.owner, spec.note, spec.labels_path, spec.labels_sha256,
                     json.dumps(list(spec.refs)), spec.rule, json.dumps(spec.pins, sort_keys=True), spec.format,
                     spec.rows, spec.content_sha256])
    finally:
        con.close()
