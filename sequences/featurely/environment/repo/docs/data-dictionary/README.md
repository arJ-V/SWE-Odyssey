# Data dictionary

What every field the store reads, keeps or writes means, as the code and the contracts define it.
This is a description of shapes and meanings, not of any particular day's data: to see what is
there, look (`bin/featctl landing show`, `bin/featctl query`, `bin/featctl inspect`).

| Page | Covers |
|---|---|
| [sources.md](sources.md) | The landing area: manifest lines and every field of every source's events |
| [offline-store.md](offline-store.md) | DuckDB: `raw.*`, `stg.*`, the `known_*` relations, run tables, `meta.runs`, `meta.datasets` |
| [features.md](features.md) | Every feature version the registry serves: type, unit, window, policy, view, readers |
| [artifacts.md](artifacts.md) | The files the jobs, consumers and tools write under `$FEATURELY_HOME` |

The online store's layout is not repeated here: it is ADR 0003's, and where each version's value
lives is its slot in `registry/registry.lock` (`bin/featctl registry show REF`). A second copy of the
layout in prose would be the one nobody updates.

## Where the definitions live

When this dictionary and its source disagree, the source wins and this page is out of date:

| For | The source of truth is |
|---|---|
| Event fields, their types, required fields and allowed values | `docs/contracts/<source>.yaml` (ADR 0014), owned by the producer |
| What ingest keeps of an event | `featurely/offline/ingest.py` (`COLUMNS`) and `featurely/offline/staging.sql` |
| Run tables and `meta.runs` | `featurely/offline/runs.py`, ADR 0002 |
| A feature version's type, window, policy and view | its registry entry, `registry/features/<name>.yaml` |
| A feature's meaning | `docs/features/catalog.md` |
| A file a job writes | the job's code (named on each row of [artifacts.md](artifacts.md)) |

## Conventions

| Kind | Written as |
|---|---|
| Instants in events and manifests | Epoch milliseconds, UTC, an integer (`time_ms`, `landed_at`, `order_time_ms`) |
| Instants in DuckDB | `TIMESTAMP` without zone, holding UTC (`event_time`, `landed_at`, `as_of`) |
| Instants in files, configuration and on the command line | ISO 8601 with `Z` (`2026-01-07T06:00:00Z`) |
| Days | UTC days. `yyyymmdd` in file names and counter fields, `YYYY-MM-DD` on the command line |
| Money | Integer minor units (cents), `amount_minor`. Averages of money are float64 minor units. Dollars only in columns named `*_usd` |
| Customer ids | `c_NNNNNN` (an account owner), `c_NNNNNN:<n>` (a family-plan member profile), `c_99NNNN` (an internal test account, with or without `:<n>`). Kinds are `registry/entities.yaml`'s patterns; everywhere else ids are opaque strings |
| Zone ids | `z_<area>_<nn>` |
| Other ids | `o_NNNNNNN` orders, `r_NNNNNN` refunds, `s_NNNNNNN` sessions, `t_NNNNNN` tickets, `e` + 12 hex digits for events (the contracts' patterns) |

Test accounts produce events like everyone else. Staging drops them, streaming handlers skip them
(`api.is_test`), and no feature counts them.
