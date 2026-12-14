"""Check `online`: what the online store holds for each online batch version, at the version's slot.

The run in force (ADR 0002) says what readers should get; the slot the lock records (ADR 0001) says
where they look. For each version this check reads, at the slot:

- every entity of the run in force (`not_loaded`: no value there; `wrong_cutoff`: a value whose
  cutoff is not the run in force's; `missing_rate`: no value, or the codec's explicit missing);
- every entity a SCAN of the view finds holding a value of the version (`holders`; `not_in_run`:
  holders absent from the run in force; `past_ttl`: holders whose value's cutoff is at or before
  the moment measured less the version's ttl).

Readers decide whether a value is current from what the store holds, against the house clock (ADR
0003), so a value past its ttl, or one no run in force has, is something a reader may be served.
Counts only; `featctl monitor online --examples N` prints a few ids for whoever is on call.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import struct

from featurely import clock
from featurely.monitor import metrics, scan
from featurely.monitor.context import Context
from featurely.monitor.freshness import in_force
from featurely.offline import db
from featurely.online import codec

CHECK = "online"


@dataclasses.dataclass
class Cell:
    """One entity's value and cutoff as read at the version's slot."""

    present: bool                # the value field exists
    value: object                # decoded; None for an explicit missing
    cutoff_ms: int | None        # decoded cutoff; None when absent or not an int


@dataclasses.dataclass
class VersionState:
    ref: str
    cutoff: dt.datetime | None              # the run in force, naive UTC
    run: set[str]
    cells: dict[str, Cell]                  # entity -> what its slot holds (run entities and holders)
    holders: set[str]
    unowned: int = 0
    truncated: bool = False

    def select(self, kind: str) -> set[str]:
        stamp = clock.to_ms(self.cutoff) if self.cutoff is not None else None
        if kind == "not_loaded":
            return {e for e in self.run if not self.cells[e].present}
        if kind == "wrong_cutoff":
            return {e for e in self.run if self.cells[e].present and self.cells[e].cutoff_ms != stamp}
        if kind == "not_in_run":
            return self.holders - self.run
        raise KeyError(kind)

    def examples(self, kind: str, n: int) -> list[str]:
        return sorted(self.select(kind))[:n]


def _decode(raw):
    try:
        return codec.decode(raw)
    except (ValueError, struct.error):
        return None


def _decode_cutoff(raw) -> int | None:
    value = _decode(raw)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def read_cells(r, slot, entities: list[str]) -> dict[str, Cell]:
    """What `slot` holds for each entity."""
    requests, layout = [], []
    for entity in entities:
        value_key, value_field = slot.value_at(entity)
        cutoff_key, cutoff_field = slot.cutoff_at(entity)
        if value_key == cutoff_key:
            requests.append((value_key, [value_field, cutoff_field]))
            layout.append((entity, 1))
        else:
            requests.append((value_key, [value_field]))
            requests.append((cutoff_key, [cutoff_field]))
            layout.append((entity, 2))
    raw = scan.hmget_many(r, requests)
    out, i = {}, 0
    for entity, width in layout:
        if width == 1:
            value_raw, cutoff_raw = raw[i]
        else:
            value_raw, cutoff_raw = raw[i][0], raw[i + 1][0]
        i += width
        out[entity] = Cell(present=value_raw is not None, value=_decode(value_raw), cutoff_ms=_decode_cutoff(cutoff_raw))
    return out


def run_entities(con, version, cutoff) -> set[str]:
    if cutoff is None or not db.table_exists(con, version.table):
        return set()
    return {row[0] for row in con.execute(f"SELECT entity_id FROM {version.table} WHERE as_of = ?", [cutoff]).fetchall()}


def state_of(ctx: Context, version, con, scans: dict[str, scan.ViewScan]) -> VersionState | None:
    record = ctx.lock.get(version.ref)
    if record is None or record.slot is None or record.slot.value is None:
        return None
    slot = record.slot
    cutoff = in_force(con, version, ctx.at)
    members = run_entities(con, version, cutoff)
    r = ctx.redis()
    if version.view not in scans:
        scans[version.view] = scan.scan_view(r, version.view, ctx.spec.online_limit)
    found = scans[version.view]
    owned, unowned = scan.owned(found.values, lambda entity: slot.value_at(entity)[0])
    cells = read_cells(r, slot, sorted(members | set(owned)))
    holders = {e for e in owned if cells[e].present}
    return VersionState(ref=version.ref, cutoff=cutoff, run=members, cells=cells, holders=holders,
                        unowned=unowned, truncated=found.truncated)


def measure_state(ctx: Context, version, state: VersionState) -> list[metrics.Measurement]:
    ref = version.ref
    notes = []
    if state.truncated:
        notes.append("the view's scan stopped at settings.online_limit")
    if state.unowned:
        notes.append(f"{state.unowned} key(s) of the view are not at the slot of the id they decode to")
    out = [metrics.Measurement(CHECK, "holders", ref, len(state.holders), "; ".join(notes))]
    if state.cutoff is None:
        for name in ("run_rows", "not_loaded", "wrong_cutoff", "missing_rate"):
            out.append(metrics.missing(CHECK, name, ref, "no run in force"))
    else:
        out.append(metrics.Measurement(CHECK, "run_rows", ref, len(state.run)))
        out.append(metrics.Measurement(CHECK, "not_loaded", ref, len(state.select("not_loaded"))))
        out.append(metrics.Measurement(CHECK, "wrong_cutoff", ref, len(state.select("wrong_cutoff"))))
        missing = sum(1 for e in state.run if state.cells[e].value is None)
        out.append(metrics.Measurement(CHECK, "missing_rate", ref,
                                       round(missing / len(state.run), 6) if state.run else None,
                                       "" if state.run else "the run in force has no rows"))
    out.append(metrics.Measurement(CHECK, "not_in_run", ref, len(state.select("not_in_run"))))
    ttl = version.ttl_delta
    if ttl is None:
        out.append(metrics.missing(CHECK, "past_ttl", ref, "the version has no ttl"))
    else:
        limit = clock.to_ms(ctx.at) - int(ttl.total_seconds() * 1000)
        past = sum(1 for e in state.holders
                   if state.cells[e].cutoff_ms is not None and state.cells[e].cutoff_ms <= limit)
        out.append(metrics.Measurement(CHECK, "past_ttl", ref, past))
    return out


def states(ctx: Context) -> list[tuple[object, VersionState | None]]:
    versions = ctx.versions("batch")
    if not versions:
        return []
    scans: dict[str, scan.ViewScan] = {}
    out = []
    with ctx.offline() as con:
        for version in versions:
            out.append((version, state_of(ctx, version, con, scans)))
    return out


def measure(ctx: Context) -> list[metrics.Measurement]:
    out: list[metrics.Measurement] = []
    for version, state in states(ctx):
        if state is None:
            out.extend(metrics.missing(CHECK, m.name, version.ref, "no value slot in registry/registry.lock")
                       for m in metrics.of_check(CHECK))
            continue
        out.extend(measure_state(ctx, version, state))
    return out
