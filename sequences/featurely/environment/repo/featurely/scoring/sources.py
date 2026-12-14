"""Sources: the rows a model scores, read as an input spec says (ADR 0011).

    frame = sources.read(cfg, spec, day)              # a Frame: {id: {input name: model input}}
    frame.rows["c_000123"]["avg_basket_usd"]          -> 41.5
    frame.raw["c_000123"]["avg_basket_usd"]           -> 4150.0, the value before its transform

`sdk`: the population is every entity with values in the spec's views (`FeatureClient.entities`),
less the excluded id kinds; values are read through the SDK, filled by each version's policy (the
framework never fills a value itself and never reads unfilled ones, ADR 0004). With
`population.accounts` each row is an account, by featurely.entities: the owner's and its member
profiles' values folded by each input's rule.

`csv`: the rows of a file under $FEATURELY_HOME that a job wrote for the scoring day; the file's
values are what that job computed, parsed by each input's type.

Rows come sorted by id. A source never drops a row it cannot transform: it raises, naming the row and
the input, because a silently missing score is worse than a failed job.
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
from pathlib import Path

from featurely import entities
from featurely.errors import FeaturelyError
from featurely.scoring.spec import CSV_TYPES, InputSpec
from featurely.scoring.transforms import TransformError


class SourceError(FeaturelyError):
    """A source that cannot be read for the day (its file is missing, a column is gone, ...)."""


@dataclasses.dataclass
class Frame:
    """What a model is given: model inputs per row id, the values before their transforms, and what
    the source saw (for a job's manifest)."""

    spec: str
    rows: dict[str, dict[str, object]]
    raw: dict[str, dict[str, object]]
    stats: dict[str, object] = dataclasses.field(default_factory=dict)
    members: dict[str, list[str]] = dataclasses.field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.rows)

    def ids(self) -> list[str]:
        return list(self.rows)


def _transform(spec: InputSpec, raw: dict[str, dict[str, object]]) -> dict[str, dict[str, object]]:
    rows = {}
    for row_id, values in raw.items():
        row = {}
        for item in spec.inputs:
            try:
                row[item.name] = item.transform(values.get(item.name), input_name=item.name)
            except TransformError as exc:
                raise SourceError(f"spec {spec.name}, row {row_id}: {exc}") from None
        rows[row_id] = row
    return rows


# --- sdk ---------------------------------------------------------------------------------------------

def population(client, spec: InputSpec) -> set[str]:
    """The entities with values in the spec's views, less the excluded id kinds."""
    out = set()
    for view in spec.population.views:
        for entity_id in client.entities(view):
            if client.registry.id_kind(spec.entity, entity_id) in spec.population.exclude_kinds:
                continue
            out.add(entity_id)
    return out


def read_sdk(cfg, spec: InputSpec, *, client=None, directory=None, only: list[str] | None = None) -> Frame:
    """The spec's rows through the SDK. `only` keeps the rows of those ids (owners, with accounts);
    `client` and `directory` are for tests (default: FeatureClient(cfg), entities.load(cfg))."""
    if client is None:
        from featurely.sdk import FeatureClient
        client = FeatureClient(cfg)
    profiles = population(client, spec)
    stats: dict[str, object] = {"profiles": len(profiles)}
    if spec.population.accounts:
        directory = directory if directory is not None else entities.load(cfg)
        plans = directory.accounts(profiles)
        if only is not None:
            wanted = set(only)
            plans = {owner: members for owner, members in plans.items() if owner in wanted}
        ids = sorted(set(plans) | {m for members in plans.values() for m in members})
        values = client.get(ids, spec.refs) if ids else {}
        by_input = {p: {i.name: (values.get(p) or {}).get(i.ref) for i in spec.inputs} for p in ids}
        raw = entities.fold(by_input, plans, {i.name: i.fold for i in spec.inputs})
        stats.update(accounts=len(plans), with_members=sum(1 for m in plans.values() if m),
                     members=sum(len(m) for m in plans.values()))
        members = {owner: list(m) for owner, m in plans.items()}
    else:
        ids = sorted(profiles if only is None else profiles & set(only))
        values = client.get(ids, spec.refs) if ids else {}
        raw = {p: {i.name: values[p].get(i.ref) for i in spec.inputs} for p in ids}
        members = {}
    raw = dict(sorted(raw.items()))
    stats["rows"] = len(raw)
    return Frame(spec=spec.name, rows=_transform(spec, raw), raw=raw, stats=stats, members=members)


# --- csv ---------------------------------------------------------------------------------------------

def read_csv(cfg, spec: InputSpec, day: dt.date, *, only: list[str] | None = None) -> Frame:
    """The spec's rows from the file a job wrote for `day`."""
    path = spec.file_for(cfg.home, day)
    if not path.is_file():
        raise SourceError(f"spec {spec.name}: no {path} for {day}; the job that writes it runs first")
    raw = _csv_rows(path, spec)
    if only is not None:
        wanted = set(only)
        raw = {k: v for k, v in raw.items() if k in wanted}
    raw = dict(sorted(raw.items()))
    return Frame(spec=spec.name, rows=_transform(spec, raw), raw=raw,
                 stats={"rows": len(raw), "file": str(path)})


def _csv_rows(path: Path, spec: InputSpec) -> dict[str, dict[str, object]]:
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = reader.fieldnames or []
        wanted = [spec.id_column] + [i.column for i in spec.inputs]
        gone = [c for c in wanted if c not in header]
        if gone:
            raise SourceError(f"spec {spec.name}: {path.name} has no column(s) {', '.join(gone)}")
        out: dict[str, dict[str, object]] = {}
        for number, line in enumerate(reader, start=2):
            row_id = line[spec.id_column]
            if row_id in out:
                raise SourceError(f"spec {spec.name}: {path.name}:{number}: {row_id} has a second row")
            row = {}
            for item in spec.inputs:
                text = line[item.column]
                if text is None or text == "":
                    row[item.name] = None
                    continue
                try:
                    row[item.name] = CSV_TYPES[item.type](text)
                except ValueError:
                    raise SourceError(f"spec {spec.name}: {path.name}:{number}: {item.column} {text!r} "
                                      f"is not {item.type}") from None
            out[row_id] = row
    return out


def read(cfg, spec: InputSpec, day: dt.date, *, client=None, directory=None,
         only: list[str] | None = None) -> Frame:
    """The spec's rows for the scoring day (an sdk source reads the online store as it is now)."""
    if spec.source == "sdk":
        return read_sdk(cfg, spec, client=client, directory=directory, only=only)
    return read_csv(cfg, spec, day, only=only)
