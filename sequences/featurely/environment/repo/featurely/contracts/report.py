"""`featctl contracts report`: the landed batches of a period checked against their contracts.

The report reads batch files from the landing area, never the offline store: a contract covers the
whole event as the producer wrote it (`items`, `refund_id`, ... included), and ingest keeps only the
columns the features use. Batches are taken by their first landing, in landing order, each batch id
once (a redelivery is the same batch, ADR 0005). A manifest line whose batch file the report cannot
read is not checked: the batch is listed as unchecked.

    report(cfg, sources=None, since=None, until=None) -> Report

`since` and `until` bound the batches' first landing (UTC; `until` defaults to the house clock,
`since` to seven days before it).
"""

from __future__ import annotations

import dataclasses
import datetime as dt

from featurely import clock, landing
from featurely.contracts import check, spec
from featurely.errors import UsageError

DEFAULT_DAYS = 7


@dataclasses.dataclass
class SourceReport:
    source: str
    owner: str
    contract_version: int
    batches: int = 0
    unchecked: list[str] = dataclasses.field(default_factory=list)
    events: int = 0
    bad_events: int = 0


@dataclasses.dataclass
class Report:
    since: dt.datetime
    until: dt.datetime
    sources: list[SourceReport]
    rows: list[check.Row]

    @property
    def violations(self) -> int:
        return sum(r.events for r in self.rows)

    def as_dict(self) -> dict:
        return {
            "since": clock.iso(self.since), "until": clock.iso(self.until),
            "sources": [dataclasses.asdict(s) for s in self.sources],
            "violations": [r.as_dict() for r in self.rows],
        }

    def lines(self) -> list[str]:
        out = [f"contracts report: batches first landed in [{clock.iso(self.since)}, {clock.iso(self.until)})"]
        for s in self.sources:
            note = f", {len(s.unchecked)} unchecked (not readable)" if s.unchecked else ""
            out.append(f"  {s.source:9} contract v{s.contract_version} ({s.owner}): {s.batches} batch(es){note}, "
                       f"{s.events} event(s), {s.bad_events} with a violation")
        if not self.rows:
            out.append("no violations")
            return out
        out.append("")
        out.append(f"{'source':9} {'type':16} {'field':14} {'kind':14} {'value':20} {'events':>6}  first .. last")
        for row in self.rows:
            v = row.violation
            span = ""
            if row.first_ms is not None:
                span = f"{clock.iso(clock.from_ms(row.first_ms))} .. {clock.iso(clock.from_ms(row.last_ms))}"
            out.append(f"{v.source:9} {v.event_type:16} {v.field:14} {v.kind:14} {(v.value or '-'):20} "
                       f"{row.events:6}  {span}")
            out.append(f"{'':9} e.g. {', '.join(row.batches)}")
        return out


def _window(since, until) -> tuple[dt.datetime, dt.datetime]:
    end = clock.as_utc(until) if until else clock.now()
    start = clock.as_utc(since) if since else end - dt.timedelta(days=DEFAULT_DAYS)
    if start >= end:
        raise UsageError(f"--since {clock.iso(start)} is not before --until {clock.iso(end)}")
    return start, end


def first_landings(cfg, source: str, start: dt.datetime, end: dt.datetime) -> list[landing.ManifestLine]:
    """The batches of `source` whose first landing is in [start, end), in landing order."""
    lo, hi = clock.to_ms(start), clock.to_ms(end)
    seen, out = set(), []
    for entry in landing.read_manifest(cfg.landing, source):
        if entry.batch_id in seen:
            continue
        seen.add(entry.batch_id)
        if lo <= entry.landed_at < hi:
            out.append(entry)
    return out


def report(cfg, sources=None, since=None, until=None) -> Report:
    contracts = spec.load_all(cfg.repo)
    wanted = list(sources) if sources else sorted(contracts)
    for source in wanted:
        if source not in landing.ALL_SOURCES:
            raise UsageError(f"unknown source {source!r}; sources: {', '.join(landing.ALL_SOURCES)}")
        if source not in contracts:
            raise UsageError(f"source {source!r} has no contract in docs/contracts/")
    start, end = _window(since, until)
    tally = check.Tally()
    out = []
    for source in wanted:
        contract = contracts[source]
        summary = SourceReport(source=source, owner=contract.owner, contract_version=contract.version)
        for entry in first_landings(cfg, source, start, end):
            if not landing.batch_path(cfg.landing, source, entry.batch_id).is_file():
                summary.unchecked.append(entry.batch_id)
                continue
            events = landing.read_batch(cfg.landing, source, entry.batch_id)
            summary.batches += 1
            summary.events += len(events)
            summary.bad_events += tally.add_batch(contract, entry.batch_id, events)
        out.append(summary)
    return Report(since=start, until=end, sources=out, rows=tally.sorted_rows())


def check_batch(cfg, batch_id: str) -> tuple[str, list[check.Row]]:
    """One batch against its source's contract: (source, rows)."""
    for source in landing.ALL_SOURCES:
        if any(e.batch_id == batch_id for e in landing.read_manifest(cfg.landing, source)):
            contract = spec.load(cfg.repo, source)
            tally = check.Tally()
            tally.add_batch(contract, batch_id, landing.read_batch(cfg.landing, source, batch_id))
            return source, tally.sorted_rows()
    raise UsageError(f"no batch {batch_id!r} in {cfg.landing}")
