# ADR 0001: Layers and naming

Status: accepted (2025-03)

## Context

The first version of the warehouse was a folder of SQL files that read the vendors' files wherever
they needed them. Three marts parsed the same Tallybird timestamps three ways, and nobody could tell
which model a dashboard really depended on.

## Decision

Models live in layers, and the layer is in the path and the name:

| Layer | Path and name | Materialized |
|---|---|---|
| staging | `models/staging/<vendor>/stg_<vendor>__<entity>` | view |
| intermediate | `models/intermediate/int_<entity>__<what>` | table |
| core | `models/marts/core/dim_<entity>`, `fct_<entity>` | table or incremental |
| marts | `models/marts/<area>/mart_<area>__<name>` | table |
| metrics | `models/metrics/mtr_<metric>` | table |

- Only staging reads `source()`, and each staging model reads exactly one source. Every other model
  reads layers below it: staging < intermediate < core < marts and metrics; marts and metrics may read
  each other.
- `models/legacy/` holds what predates the layers. No model outside it reads a legacy model.
- Models are SQL. No Python models.
- The project does not override dbt's or dbt-duckdb's macros or materializations, directly or through
  `dispatch`; `generate_schema_name` is the one macro every project may set. It installs no packages.
- No dbt snapshots: histories are derived from the dated drops (ADR 0006).
- Exemptions to any rule are listed in `ducklint.toml` with an owner, a ticket and an expiry, and must
  still match a finding.

## Consequences

ducklint's `H1-*` rules enforce this. Parsing a vendor's file happens once, in its staging model. A
change to how dbt builds things is a change to dbt, not to this project.
