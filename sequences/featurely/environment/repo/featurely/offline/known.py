"""What the store knew at an instant (ADR 0002, "Known at t").

A batch is known from the millisecond after it lands: known at t if and only if landed_at < t.
A batch can land days after its events happened, and a late or redelivered batch can land after
a cutoff that its events precede, so event time alone never decides what a run may use.

Feature SQL reads the relations made here, never the staging views:

    known_orders, known_refunds, known_sessions, known_support

recreate(con, as_of) replaces them with the staging rows known at `as_of`, on this connection,
before each evaluation of a feature at `as_of`.
"""

from __future__ import annotations

import datetime as dt

from featurely import clock

RELATIONS = {
    "known_orders": "stg.orders",
    "known_refunds": "stg.refunds",
    "known_sessions": "stg.sessions",
    "known_support": "stg.support",
}


def literal(t: dt.datetime) -> str:
    return "TIMESTAMP '" + clock.to_naive_utc(t).isoformat(sep=" ") + "'"


def recreate(con, as_of: dt.datetime) -> None:
    """The known_* relations as of `as_of` (aware, or naive UTC)."""
    bound = literal(as_of)
    for relation, view in RELATIONS.items():
        con.execute(f"CREATE OR REPLACE TEMP VIEW {relation} AS SELECT * FROM {view} WHERE landed_at < {bound}")
