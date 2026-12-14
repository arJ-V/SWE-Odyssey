"""Builder rules: how a training set picks, for each label and batch version, the run whose value it
holds (ADR 0010, docs/runbooks/training-sets.md).

A rule is a function rule(versions, labels, pins) -> SQL that selects the rows of the temp table
`labels` (row_no, customer_id, label_time naive UTC, label columns...) in row_no order, without
row_no, with one column per version named <name>__v<k>, filled by the version's missing-value policy
(featurely.policy.sql_fill).

`pins` fixes what a rule may read from the offline store, so that a saved dataset rebuilds to the same
rows later (featurely.datasets): pins_for() computes them when a set is built, and the dataset's spec
records them with the rule's name. Rules are only ever added: a saved dataset names the rule it was
built under, and `featctl dataset reproduce` must keep finding it. CURRENT is the rule
`build-train-set` uses.

    latest_run   every label gets the customer's row from the version's latest run
                 (featurely/training/pit.py); pinned, the run of each version recorded when the set
                 was built (an ISO cutoff per ref)
"""

from __future__ import annotations

from typing import Callable

from featurely import policy
from featurely.errors import UsageError
from featurely.registry import Version
from featurely.training import pit

Rule = Callable[[list[Version], str, dict], str]


def _select(columns: list[str], labels: str, joins: list[str], ctes: list[str] | None = None) -> str:
    head = ("WITH " + ",\n".join(ctes) + "\n") if ctes else ""
    return (f"{head}SELECT l.* EXCLUDE (row_no){''.join(', ' + c for c in columns)}\n"
            f"FROM {labels} l\n" + "\n".join(joins) + "\nORDER BY l.row_no")


def latest_run(versions: list[Version], labels: str, pins: dict) -> str:
    if not pins:
        return pit.training_sql(versions, labels)
    columns, joins = [], []
    for i, version in enumerate(versions):
        alias = f"f{i}"
        pinned = pins.get(version.ref)
        run = (f"TIMESTAMP '{pinned.replace('T', ' ').rstrip('Z')}'" if pinned else
               f"(SELECT max(as_of) FROM meta.runs WHERE ref = '{version.ref}')")
        joins.append(f"LEFT JOIN {version.table} {alias} ON {alias}.entity_id = l.customer_id AND {alias}.as_of = {run}")
        columns.append(f"{policy.sql_fill(version, f'{alias}.value')} AS {version.column}")
    return _select(columns, labels, joins)


def _latest_run_pins(con, versions: list[Version]) -> dict:
    out = {}
    for version in versions:
        row = con.execute("SELECT strftime(max(as_of), '%Y-%m-%dT%H:%M:%SZ') FROM meta.runs WHERE ref = ?",
                          [version.ref]).fetchone()
        if row and row[0]:
            out[version.ref] = row[0]
    return out


RULES: dict[str, Rule] = {"latest_run": latest_run}
PINS: dict[str, Callable] = {"latest_run": _latest_run_pins}
CURRENT = "latest_run"


def get(name: str) -> Rule:
    if name not in RULES:
        raise UsageError(f"unknown builder rule {name!r}; rules: {', '.join(sorted(RULES))}")
    return RULES[name]


def pins_for(con, name: str, versions: list[Version]) -> dict:
    """What a set built now under rule `name` reads, to rebuild it to the same rows later."""
    get(name)
    compute = PINS.get(name)
    return compute(con, versions) if compute else {}


def training_sql(versions: list[Version], labels: str = "labels", rule: str | None = None,
                 pins: dict | None = None) -> str:
    return get(rule or CURRENT)(versions, labels, dict(pins or {}))
