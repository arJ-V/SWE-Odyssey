# ADR 0007: Streaming features

Status: accepted (2025-11)

## Context

Dispatch wants zone demand within a minute of an order, not after the night's run.

## Decision

A streaming feature version keeps counters in the online store, updated from the landing area as
batches land.

- **One handler module per version**: `featurely/stream/handlers/<name>_v<k>.py`, which imports only
  `featurely.stream.api` (the handler API, which belongs to the tool, ADR 0001). It declares the
  landing `SOURCES` it reads and `handle(event)`, which maps one event to increments
  `(entity, UTC day, input, delta)` built with `api.increment`. Test accounts are skipped with
  `api.is_test`. The handler module is part of the version's published definition: its hash is in
  the lock.
- **Counters** live in `fl:st:<view>:<entity>`, field `<feature>|<yyyymmdd>|<input>` (ADR 0003), as
  plain integers. A version's registry entry names its inputs and how the SDK aggregates them over
  the version's window (`stream: {inputs, aggregation}`).
- **The consumer** (`featurely/stream/consumer.py`, `featctl stream`) reads each source's manifest
  from its cursor, applies every line that landed before the house clock, skips batch ids it has
  applied (redeliveries), and writes each batch's increments, the batch id and the new cursor in one
  MULTI/EXEC. It stops at the first line that has not landed yet.
- **Rebuild** (`featctl stream --rebuild REF`) recomputes one version's counters from the landing
  area up to the consumer's position. Deploy rebuilds a version that is new or whose definition or
  slot changed since it was last built.
- **The consumer never opens the offline store.** It runs next to Redis on the stream host, and
  DuckDB lets one process at a time hold the file read-write: the nightly jobs own it. Rebuilds run
  inside deploy, after the offline component, and may read the offline store.

## Consequences

- `zone_orders_today@1` is online only: training sets and parity-check skip it.
- A fix to a published handler changes its version's hash: an amendment (ADR 0001), after which
  deploy rebuilds that version's counters.
