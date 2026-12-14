"""Prototype (2025-06, not wired in): point-in-time training values with DuckDB's ASOF JOIN.

Joins each label to the entity's most recent snapshot row strictly before the label's time, per
version. It was meant to replace the latest-run lookup in pit.py and stalled when the label files
changed format. Kept for reference; nothing imports it.
"""

from __future__ import annotations

from featurely.registry import Version


def asof_sql(versions: list[Version], labels: str = "labels") -> str:
    columns, joins = [], []
    for i, version in enumerate(versions):
        alias = f"a{i}"
        joins.append(f"ASOF LEFT JOIN {version.table} {alias} "
                     f"ON {alias}.entity_id = l.customer_id AND l.label_time > {alias}.as_of")
        columns.append(f"{alias}.value AS {version.column}")
    return (f"SELECT l.* EXCLUDE (row_no){''.join(', ' + c for c in columns)}\n"
            f"FROM {labels} l\n" + "\n".join(joins) + "\nORDER BY l.row_no")
