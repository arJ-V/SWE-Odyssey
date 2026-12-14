"""Ingest the landing area into raw.batches and raw.events, by batch_id (ADR 0005).

A batch is ingested once, at its first landing: a redelivery repeats the batch's seq and batch_id
on a later manifest line and is skipped. Manifest lines are read in file order, which is landing
order (landed_at never decreases down a manifest); `seq` is the producer's and may be out of order.
Only batches that have landed by the house clock are ingested.
"""

from __future__ import annotations

from featurely import clock, landing
from featurely.errors import LandingError

COLUMNS = {
    "event_id": "VARCHAR", "type": "VARCHAR", "customer_id": "VARCHAR", "zone_id": "VARCHAR",
    "order_id": "VARCHAR", "time_ms": "BIGINT", "order_time_ms": "BIGINT", "amount_minor": "BIGINT",
    "reason": "VARCHAR", "platform": "VARCHAR", "topic": "VARCHAR", "owner_id": "VARCHAR",
}
_COLUMNS_SQL = "{" + ", ".join(f"'{name}': '{kind}'" for name, kind in COLUMNS.items()) + "}"


def ingest(con, cfg) -> dict[str, int]:
    """Ingest every landed batch not ingested yet; batches per source."""
    now_ms = clock.to_ms(clock.now())
    counts = {}
    for source in landing.ALL_SOURCES:
        known = {row[0] for row in con.execute("SELECT batch_id FROM raw.batches WHERE source = ?", [source]).fetchall()}
        first: dict[str, landing.ManifestLine] = {}
        for entry in landing.read_manifest(cfg.landing, source):
            if entry.landed_at >= now_ms:
                break
            if entry.batch_id not in known and entry.batch_id not in first:
                first[entry.batch_id] = entry
        counts[source] = len(first)
        if not first:
            continue
        paths = []
        for batch_id in first:
            path = landing.batch_path(cfg.landing, source, batch_id)
            if not path.is_file():
                raise LandingError(f"{source} batch {batch_id} is in the manifest but {path} does not exist")
            paths.append(str(path))
        con.execute("BEGIN TRANSACTION")
        try:
            con.execute(
                f"""INSERT INTO raw.events
                    SELECT ?, regexp_extract(filename, '([^/]+)\\.jsonl$', 1), event_id, type, customer_id,
                           zone_id, order_id, time_ms, order_time_ms, amount_minor, reason, platform, topic
                    FROM read_json(?, format = 'newline_delimited', columns = {_COLUMNS_SQL}, filename = true)""",
                [source, paths])
            con.executemany("INSERT INTO raw.batches VALUES (?, ?, ?, ?, ?)",
                            [(source, e.batch_id, e.seq, clock.to_naive_utc(clock.from_ms(e.landed_at)), e.events)
                             for e in first.values()])
            if source == landing.ACCOUNTS:
                _account_owners(con, paths)
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
    return counts


def _account_owners(con, paths: list[str]) -> None:
    """The owner of the plan each accounts change names (ADR 0012), into raw.account_owners by batch and
    event. raw.events holds the accounts events like every other; owner_id is the one field of theirs
    it has no column for (its columns are what features read)."""
    con.execute(
        f"""INSERT INTO raw.account_owners
            SELECT regexp_extract(filename, '([^/]+)\\.jsonl$', 1), event_id, owner_id
            FROM read_json(?, format = 'newline_delimited', columns = {_COLUMNS_SQL}, filename = true)
            WHERE owner_id IS NOT NULL""",
        [paths])
