"""The accounts source in the offline store, read-only (stg.accounts, featurely/offline/staging.sql).

The directory reads the offline store, not the landing area: ingest has already taken each batch
once, at its first landing, with the instant it landed (raw.batches), and test accounts are dropped
in staging. The online store holds no accounts: what is served there is feature values.

A reader opens the offline store read-only and briefly. DuckDB lets one process hold the file
read-write: a reader that runs while the offline job holds it fails with DuckDB's lock error, which
names the holder's PID; the nightly schedule runs the directory's readers after the offline job.
"""

from __future__ import annotations

import datetime as dt

from featurely import clock
from featurely.entities.directory import Change
from featurely.offline import db

QUERY = """
SELECT event_id, type, customer_id, owner_id, epoch_ms(event_time), reason, batch_id, epoch_ms(landed_at)
FROM stg.accounts
{where}
ORDER BY event_time, event_id
"""


def changes(cfg, until: dt.datetime | None = None, profile: str | None = None) -> list[Change]:
    """The membership changes of batches that landed before `until` (default: all ingested), of one
    profile when `profile` is given. [] for a store without an offline store or without
    stg.accounts."""
    if not cfg.offline_path.is_file():
        return []
    con = db.connect(cfg, read_only=True)
    try:
        if not db.table_exists(con, "stg.accounts"):
            return []
        clauses, params = [], []
        if until is not None:
            clauses.append("landed_at < ?")
            params.append(clock.to_naive_utc(until))
        if profile is not None:
            clauses.append("customer_id = ?")
            params.append(profile)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = con.execute(QUERY.format(where=where), params).fetchall()
    finally:
        con.close()
    return [Change(event_id=r[0], type=r[1], profile=r[2], owner=r[3] or "", time_ms=int(r[4]),
                   reason=r[5], batch_id=r[6], landed_ms=int(r[7])) for r in rows]
