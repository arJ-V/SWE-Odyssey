"""Erasure in the offline store: the customer's events and the rows of every run (ADR 0012).

- raw.events: every event whose customer_id is the id, whatever its source. The owner_id
  of the customer's own accounts changes (raw.account_owners) goes with them; a change of another
  profile that names the customer as its plan's owner is that profile's record and stays.
- snap.<name>__v<k>: the customer's row in every run of every batch version (any entity column value
  equal to the id: run tables are keyed by entity_id).
- meta.runs: each touched run's `rows` goes down by the rows removed. Runs are not recomputed: the
  other customers' values in them are what they were, and a run's definition hash still holds. A
  later restatement (a definition change) recomputes from raw.events, which no longer has the
  customer.

raw.batches keeps its rows: a batch's `events` is the producer's count, like its manifest line.
Saved datasets (meta.datasets) record specs, not rows; a saved set whose label file held the customer
no longer reproduces its recorded content hash once the artifacts step has rewritten that label
file. datasets_built_from() names them for the request's record.
"""

from __future__ import annotations

import json
import re

from featurely.entities.erasure.found import Found
from featurely.offline import db

RUN_TABLE = re.compile(r"^(?P<name>[a-z][a-z0-9_]*)__v(?P<version>[1-9][0-9]*)$")


def run_tables(con) -> list[str]:
    """The run tables in the store (snap.<name>__v<k>), whatever the registry says today: a retired
    version's runs hold customers too."""
    rows = con.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'snap' "
                       "ORDER BY table_name").fetchall()
    return [r[0] for r in rows if RUN_TABLE.match(r[0])]


def _ref(table: str) -> str:
    match = RUN_TABLE.match(table)
    return f"{match.group('name')}@{match.group('version')}"


def scan(con, entity_id: str) -> list[Found]:
    out = []
    if db.table_exists(con, "raw.events"):
        for source, n in con.execute("SELECT source, count(*) FROM raw.events WHERE customer_id = ? "
                                     "GROUP BY source ORDER BY source", [entity_id]).fetchall():
            out.append(Found("offline", f"raw.events ({source})", int(n)))
    for table in run_tables(con):
        n = con.execute(f"SELECT count(*) FROM snap.{table} WHERE entity_id = ?", [entity_id]).fetchone()[0]
        if n:
            out.append(Found("offline", f"snap.{table}", int(n), f"{n} run(s)"))
    return out


def remove(con, entity_id: str) -> list[Found]:
    """Delete the customer's rows in one transaction; what was removed."""
    found = scan(con, entity_id)
    if not found:
        return []
    con.execute("BEGIN TRANSACTION")
    try:
        if db.table_exists(con, "raw.account_owners"):
            con.execute("""DELETE FROM raw.account_owners AS o WHERE EXISTS (
                               SELECT 1 FROM raw.events e WHERE e.source = 'accounts' AND e.customer_id = ?
                               AND e.batch_id = o.batch_id AND e.event_id = o.event_id)""", [entity_id])
        con.execute("DELETE FROM raw.events WHERE customer_id = ?", [entity_id])
        for table in run_tables(con):
            con.execute(f"""UPDATE meta.runs SET rows = meta.runs.rows - gone.n
                            FROM (SELECT as_of, count(*) AS n FROM snap.{table}
                                  WHERE entity_id = ? GROUP BY as_of) AS gone
                            WHERE meta.runs.ref = ? AND meta.runs.as_of = gone.as_of""", [entity_id, _ref(table)])
            con.execute(f"DELETE FROM snap.{table} WHERE entity_id = ?", [entity_id])
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return found


def datasets_built_from(con, label_files: set[str]) -> list[str]:
    """The saved datasets whose label file (relative to $FEATURELY_HOME) is one of `label_files`."""
    if not label_files or not db.table_exists(con, "meta.datasets"):
        return []
    rows = con.execute("SELECT name, labels_path, refs FROM meta.datasets ORDER BY name").fetchall()
    return [f"{name} ({len(json.loads(refs))} ref(s), labels {path})"
            for name, path, refs in rows if path in label_files]
