"""The offline store: DuckDB at $FEATURELY_HOME/offline.duckdb (ADR 0002, docs/architecture.md).

    raw.batches, raw.events          the landing area, ingested by batch_id (ingest.py)
    stg.orders, stg.refunds,
    stg.sessions, stg.support        staging views, test accounts dropped (staging.sql)
    snap.<name>__v<k>                one run per UTC day of each published batch version
                                     (entity_id, as_of, value)
    meta.runs                        (ref, as_of, computed_at, definition_sha, rows, served_from,
                                     served_until): one row per run

Open it only with featurely.offline.db.connect().
"""
