"""`featctl build-train-set`: label rows in input order, label_time as a TIMESTAMP, one column per
ref named <name>__v<k>, written as Parquet (default) or CSV, under the builder rule in use
(featurely/training/rules.py; a saved dataset passes its own rule and pins, featurely.datasets)."""

from __future__ import annotations

from pathlib import Path

from featurely import registry
from featurely.errors import UsageError
from featurely.offline import db
from featurely.training import labels as label_files
from featurely.training import rules

FORMATS = ("parquet", "csv")


def _column_type(values: list[str]) -> str:
    for kind, parse in (("BIGINT", int), ("DOUBLE", float)):
        try:
            for value in values:
                parse(value)
            return kind
        except ValueError:
            continue
    return "VARCHAR"


def build(cfg, labels_path, refs, out_path, fmt: str = "parquet", rule: str | None = None,
          pins: dict | None = None, quiet: bool = False, with_content: bool = False, pin: bool = False) -> dict:
    """Build a training set. `pins` rebuilds under recorded pins (featurely.datasets); `pin` records
    what the rule reads now, for a set being saved. A plain build-train-set does neither."""
    if fmt not in FORMATS:
        raise UsageError(f"--format must be one of {', '.join(FORMATS)}")
    reg = registry.load(cfg.repo)
    versions = [reg.version(ref) for ref in refs]
    if not versions:
        raise UsageError("--refs names no feature version")
    for version in versions:
        if version.mode == "streaming" or not version.sql:
            raise UsageError(f"{version.ref}: no offline definition")
        if not version.served:
            raise UsageError(f"{version.ref} is not published")
    labels = label_files.read(labels_path)
    extra = [c for c in labels.columns if c not in label_files.REQUIRED]
    types = {c: _column_type([row[c] for row in labels.rows]) for c in extra}
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    con = db.connect(cfg)
    try:
        definition = ", ".join(["row_no BIGINT", "customer_id VARCHAR", "label_time TIMESTAMP"]
                               + [f'"{c}" {types[c]}' for c in extra])
        con.execute(f"CREATE OR REPLACE TEMP TABLE labels ({definition})")
        con.executemany(f"INSERT INTO labels VALUES ({', '.join('?' * (3 + len(extra)))})",
                        [[i, row["customer_id"], labels.times[i]] + [row[c] for c in extra]
                         for i, row in enumerate(labels.rows)])
        rule = rule or rules.CURRENT
        if pins is None:
            pins = rules.pins_for(con, rule, versions) if pin else {}
        query = rules.training_sql(versions, rule=rule, pins=pins)
        options = "FORMAT parquet" if fmt == "parquet" else "FORMAT csv, HEADER"
        con.execute(f"COPY ({query}) TO '{out}' ({options})")
        content = con.execute(f"SELECT * FROM ({query})").fetchall() if with_content else None
    finally:
        con.close()
    if not quiet:
        print(f"[train] {len(labels.rows)} label(s) x {len(versions)} feature(s) -> {out}", flush=True)
    result = {"rows": len(labels.rows), "out": str(out), "format": fmt, "rule": rule, "pins": pins}
    if with_content:
        result["content"] = content
    return result
