"""The exports component (ADR 0013): each exports/*.yml writes models' columns into DH_LAKE_ROOT, for a tool
outside the warehouse to read.

A spec names one model, or several as `sections` (one file each, under the spec's `path` as a directory):

    name: crm_account_billing           the export's name; the file's stem by convention
    owner: sales-ops@duckhouse.invalid  who reads the file, and is told before its contract changes
    model: mart_exports__crm_account_billing
    format: jsonl                       csv (with a header), parquet or jsonl (one JSON object per line)
    path: crm/account_billing.jsonl     under DH_LAKE_ROOT; a directory with `sections` or `partition_by`
    key: [account_id]                   columns no two rows may share (the reader upserts by them)
    partition_by: [month]               parquet and csv only: one file per value, hive-style (month=.../)
    columns:                            the contract: each column and its DuckDB type, in file order
      account_id: varchar
      balance_usd: decimal(18,2)

`columns` may also be a plain list of names (specs from before the contracts, ADR 0013); their types are
not checked. A model outside models/marts/ and models/metrics/ is refused unless the spec (or the section)
carries an `exemption` with a ticket, as a ducklint exemption does.

Every spec is checked before any file is written: the model exists, it may be exported, every column is
there with the type the contract pins, and the key is unique. One failure refuses the whole component and
leaves the lake as it was. Each file is written beside its target and moved into place, so a reader never
sees half a file.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import yaml

from . import REPO, lake_root, warehouse, work

FORMATS = {"csv": "format csv, header true", "parquet": "format parquet", "jsonl": "format json"}
EXPORTABLE = ("models/marts/", "models/metrics/")
NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class Refused(Exception):
    """A spec that cannot be exported as written."""


@dataclass
class Part:
    """One file (or one partitioned directory) of an export."""

    export: str
    label: str
    model: str
    fmt: str
    path: Path
    columns: list[str]
    types: dict[str, str] = field(default_factory=dict)
    key: list[str] = field(default_factory=list)
    partition_by: list[str] = field(default_factory=list)
    exemption: dict | None = None
    relation: str = ""


def norm_type(text: str) -> str:
    return re.sub(r"\s+", "", str(text).lower())


def parse_columns(where: str, raw) -> tuple[list[str], dict[str, str]]:
    if isinstance(raw, list) and raw and all(isinstance(c, str) for c in raw):
        return list(raw), {}
    if isinstance(raw, dict) and raw:
        return list(raw), {name: norm_type(kind) for name, kind in raw.items()}
    raise Refused(f"{where}: columns must be a list of names or a mapping of names to types")


def parts_of(spec_path: Path, spec: dict) -> list[Part]:
    name = spec.get("name")
    if not isinstance(name, str) or not NAME.match(name):
        raise Refused(f"{spec_path.name}: no valid name")
    fmt = spec.get("format", "csv")
    if fmt not in FORMATS:
        raise Refused(f"export {name}: format {fmt!r} is not one of {', '.join(FORMATS)}")
    if not spec.get("path"):
        raise Refused(f"export {name}: no path")
    base = lake_root() / spec["path"]
    if lake_root().resolve() not in (base.resolve(), *base.resolve().parents):
        raise Refused(f"export {name}: path {spec['path']!r} leaves the lake")
    sections = spec.get("sections")
    if sections is None:
        entries = [(name, base, spec)]
    elif isinstance(sections, list) and sections and "model" not in spec:
        entries = []
        for section in sections:
            label = section.get("name") if isinstance(section, dict) else None
            if not isinstance(label, str) or not NAME.match(label):
                raise Refused(f"export {name}: a section has no valid name")
            suffix = ".jsonl" if fmt == "jsonl" else f".{fmt}"
            entries.append((f"{name}.{label}", base / f"{label}{suffix}", section))
        if len({label for label, _, _ in entries}) != len(entries):
            raise Refused(f"export {name}: two sections share a name")
    else:
        raise Refused(f"export {name}: give either model or a list of sections")
    parts = []
    for label, path, entry in entries:
        if not entry.get("model"):
            raise Refused(f"export {label}: no model")
        columns, types = parse_columns(f"export {label}", entry.get("columns"))
        key = list(entry.get("key", []))
        partition_by = list(entry.get("partition_by", []))
        if partition_by and fmt == "jsonl":
            raise Refused(f"export {label}: partition_by is for csv and parquet files")
        for column in key + partition_by:
            if column not in columns:
                raise Refused(f"export {label}: {column} is not one of its columns")
        exemption = entry.get("exemption")
        if exemption is not None and not (isinstance(exemption, dict) and exemption.get("ticket")):
            raise Refused(f"export {label}: an exemption names its ticket")
        parts.append(Part(name, label, entry["model"], fmt, path, columns, types, key, partition_by, exemption))
    return parts


def load() -> list[Part]:
    parts: list[Part] = []
    for spec_path in sorted((REPO / "exports").glob("*.yml")):
        spec = yaml.safe_load(spec_path.read_text())
        if not isinstance(spec, dict):
            raise Refused(f"{spec_path.name}: not a mapping")
        parts += parts_of(spec_path, spec)
    seen: dict[Path, str] = {}
    for part in parts:
        if part.path in seen:
            raise Refused(f"export {part.label}: writes {part.path}, as {seen[part.path]} does")
        seen[part.path] = part.label
    return parts


def check(part: Part, nodes: dict, con: duckdb.DuckDBPyConnection) -> None:
    node = nodes.get(f"model.duckhouse.{part.model}")
    if node is None:
        raise Refused(f"export {part.label}: no model {part.model}")
    if not node["original_file_path"].startswith(EXPORTABLE) and part.exemption is None:
        raise Refused(f"export {part.label}: {part.model} is not a mart or a metric (ADR 0013)")
    part.relation = node["relation_name"]
    try:
        described = con.execute(f"describe {part.relation}").fetchall()
    except duckdb.Error as exc:
        raise Refused(f"export {part.label}: {part.relation} cannot be read: {str(exc).splitlines()[0]}") from exc
    actual = {row[0]: norm_type(row[1]) for row in described}
    for column in part.columns:
        if column not in actual:
            raise Refused(f"export {part.label}: {part.model} has no column {column}")
        pinned = part.types.get(column)
        if pinned and pinned != actual[column]:
            raise Refused(f"export {part.label}: {part.model}.{column} is {actual[column]}, the contract says {pinned}")
    if part.key:
        keys = ", ".join(part.key)
        dupes = con.execute(f"select count(*) from (select {keys} from {part.relation} group by all "
                            f"having count(*) > 1)").fetchone()[0]
        if dupes:
            raise Refused(f"export {part.label}: {dupes} value(s) of ({keys}) on more than one row")


def write(part: Part, con: duckdb.DuckDBPyConnection) -> int:
    columns = ", ".join(part.columns)
    query = f"select {columns} from {part.relation} order by all"
    rows = con.execute(f"select count(*) from {part.relation}").fetchone()[0]
    part.path.parent.mkdir(parents=True, exist_ok=True)
    staged = part.path.with_name(f".{part.path.name}.writing")
    if staged.is_dir():
        shutil.rmtree(staged)
    elif staged.exists():
        staged.unlink()
    options = FORMATS[part.fmt]
    if part.partition_by:
        options += f", partition_by ({', '.join(part.partition_by)})"
    con.execute(f"copy ({query}) to '{staged}' ({options})")
    if part.path.is_dir():
        shutil.rmtree(part.path)
    elif part.path.exists():
        part.path.unlink()
    staged.rename(part.path)
    return rows


def run() -> int:
    try:
        parts = load()
    except (Refused, yaml.YAMLError) as exc:
        print(f"dh deploy: {exc}")
        return 1
    nodes = json.loads((work() / "target" / "manifest.json").read_text())["nodes"]
    con = duckdb.connect(str(warehouse()), read_only=True)
    try:
        try:
            for part in parts:
                check(part, nodes, con)
        except Refused as exc:
            print(f"dh deploy: {exc}; no export written")
            return 1
        for part in parts:
            rows = write(part, con)
            print(f"dh deploy: export {part.label} -> {part.path} ({rows} rows)")
    finally:
        con.close()
    return 0
