# ADR 0002: Time and runs

Status: accepted (2025-03)

## Context

Our first training sets used values the store did not have yet at the label's moment, and a run
computed at 23:30 on a batch host in Chicago once landed on the wrong day. Both were the same
mistake: not saying which instant a value is as of, and in which zone.

## Decision

**UTC everywhere.** Instants are epoch milliseconds in the landing area, naive `TIMESTAMP` holding
UTC in DuckDB, ISO-8601 with `Z` in configuration and on the command line. The batch hosts run with
`TZ=America/Chicago`; nothing may depend on that.

**One clock.** "Now" comes only from `featurely.clock.now()`: `FEATURELY_NOW` when it is set (the
sandbox replays a frozen copy of the week of 2 March 2026), else the system clock. The helpers
`utc_day(ms)`, `day_start(t)` and `to_naive_utc(t)` are there too. DuckDB is opened only through
`featurely.offline.db.connect()`, which sets the session zone to UTC (a DuckDB connection otherwise
takes the process's zone, and `TIMESTAMP WITH TIME ZONE` values follow it) and DuckDB's home
directory.

**Known at t.** A batch is known from the millisecond after it lands: known at `t` if and only if
its `landed_at < t`. Feature SQL reads `known_orders`, `known_refunds`, `known_sessions` and
`known_support`, which `featurely/offline/known.py` recreates for each evaluation as the staging rows
known at `$as_of`; never the staging views or the raw tables (`featctl validate`, H1-known-at).

**Windows are half-open** on event time: `[$as_of - w, $as_of)`. A window never uses `BETWEEN`
(H1-window). Streaming windows are whole UTC days up to now.

**Runs.** Each published batch version gets one run per UTC day: cutoff `C` at 00:00Z, one row per
entity with at least one qualifying event in its window as known at `C`. Runs are sparse: an entity
absent from a run has no value in it. A run is stored in `snap.<name>__v<k>` and recorded in
`meta.runs` (`ref`, `as_of`, `computed_at`, `definition_sha`, `rows`, `served_from`,
`served_until`). Each version has its own runs, and a night's jobs may fail for one version or for
all of them.

**Serving a run.** Each batch version has its own `lag` and `ttl` (its registry entry; `meta.runs`
records both for each run, as `served_from = C + lag` and `served_until = C + ttl`). Run `C` is
served from `C + lag` until the next run is served, and never at or after `C + ttl`. At time `t`
the run in force for a version is its latest run with `C + lag <= t`, provided `t < C + ttl`. If
there is none, or the entity is absent from it, or its value is NULL, the value is missing and its
version's missing-value policy applies (ADR 0004).

## Consequences

- A run can be recomputed at any time and gives the same rows: it depends on its cutoff and the
  landing area, not on when it was computed.
- A batch that lands late counts from the first cutoff after it landed.
- Code that needs the time asks the clock; the gate (H1-clock) finds `datetime.now()` and friends
  anywhere else, and `current_date` and the like in feature SQL.
