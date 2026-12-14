"""Feature values for training sets.

Each label row gets, for every requested batch version, the customer's row from the version's
latest run, filled by the version's missing-value policy (featurely.policy.sql_fill). Columns are
named <name>__v<k> (C2).
"""

from __future__ import annotations

from featurely import policy
from featurely.registry import Version


def training_sql(versions: list[Version], labels: str = "labels") -> str:
    """SELECT the label rows (in input order, without row_no) with one column per version."""
    columns, joins = [], []
    for i, version in enumerate(versions):
        alias = f"f{i}"
        joins.append(
            f"LEFT JOIN {version.table} {alias} ON {alias}.entity_id = l.customer_id AND {alias}.as_of = "
            f"(SELECT max(as_of) FROM meta.runs WHERE ref = '{version.ref}')")
        columns.append(f"{policy.sql_fill(version, f'{alias}.value')} AS {version.column}")
    return (f"SELECT l.* EXCLUDE (row_no){''.join(', ' + c for c in columns)}\n"
            f"FROM {labels} l\n" + "\n".join(joins) + "\nORDER BY l.row_no")
