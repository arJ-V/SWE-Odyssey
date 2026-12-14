"""Training/serving parity (ADR 0006): `featctl parity-check [--at ISO] [--sample N] [--ref REF]...`.

For each online version, a sample of entities (default featurely.yaml parity.sample per version,
drawn with a seed from the date of `at`; a sample at least as large as the population checks every
entity) is read twice: through the SDK at `at`, and as a training set built at that moment would
hold it. Any difference is a MISMATCH line, and featctl exits 1.

Streaming versions have no offline definition and are skipped.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import random

from featurely import clock, policy, registry
from featurely.errors import UsageError
from featurely.offline import db, runs
from featurely.sdk import FeatureClient


@dataclasses.dataclass
class Report:
    at: str
    refs: int = 0
    checked: int = 0
    mismatched: int = 0
    lines: list[str] = dataclasses.field(default_factory=list)


def _offline(con, version, entity_ids: list[str]) -> dict[str, object]:
    """The value of each entity in the version's latest run, filled by its policy."""
    latest = runs.latest(con, version.ref)
    con.execute("CREATE OR REPLACE TEMP TABLE parity_ids (entity_id VARCHAR)")
    con.executemany("INSERT INTO parity_ids VALUES (?)", [(e,) for e in entity_ids])
    rows = con.execute(
        f"SELECT p.entity_id, {policy.sql_fill(version, 's.value')} FROM parity_ids p "
        f"LEFT JOIN {version.table} s ON s.entity_id = p.entity_id AND s.as_of = ?", [latest]).fetchall()
    return dict(rows)


def _population(con, version) -> list[str]:
    latest = runs.latest(con, version.ref)
    if latest is None:
        return []
    return [row[0] for row in con.execute(
        f"SELECT entity_id FROM {version.table} WHERE as_of = ? ORDER BY entity_id", [latest]).fetchall()]


def _same(a, b) -> bool:
    if isinstance(a, float) or isinstance(b, float):
        return a is not None and b is not None and abs(float(a) - float(b)) <= 1e-12 * max(1.0, abs(float(b)))
    return a == b


def check(cfg, at=None, sample=None, refs=None) -> Report:
    moment: dt.datetime = clock.parse(at) if isinstance(at, str) else (at or clock.now())
    reg = registry.load(cfg.repo)
    if refs:
        versions = [reg.version(ref) for ref in refs]
        for version in versions:
            if not (version.online and version.served):
                raise UsageError(f"{version.ref} is not served online")
    else:
        versions = reg.online()
    size = int(sample if sample is not None else cfg.settings["parity"]["sample"])
    if size < 1:
        raise UsageError("--sample must be at least 1")
    report = Report(at=clock.iso(moment), refs=len(versions))
    client = FeatureClient(cfg, now=moment)
    con = db.connect(cfg)
    try:
        for version in versions:
            if version.mode == "streaming":
                report.lines.append(f"SKIP {version.ref}: no offline definition")
                continue
            population = _population(con, version)
            if size >= len(population):
                chosen = population
            else:
                chosen = sorted(random.Random(f"{moment.date().isoformat()}:{version.ref}").sample(population, size))
            offline = _offline(con, version, chosen)
            online = client.get(chosen, [version.ref])
            bad = 0
            for entity_id in chosen:
                served, trained = online[entity_id][version.ref], offline.get(entity_id)
                if not _same(served, trained):
                    bad += 1
                    report.lines.append(f"MISMATCH {version.ref} {entity_id} online={served} offline={trained}")
            report.checked += len(chosen)
            report.mismatched += bad
            report.lines.append(f"parity {version.ref} at {report.at}: {len(chosen)} checked, {bad} mismatched")
    finally:
        con.close()
    report.lines.append(f"parity: {report.refs} ref(s), {report.mismatched} mismatched value(s)")
    return report
