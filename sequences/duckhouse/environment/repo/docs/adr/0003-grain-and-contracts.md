# ADR 0003: Grain and contracts

Status: accepted (2025-05)

## Context

A join that fanned out doubled a quarter's revenue for two weeks before anyone noticed. The model had
a primary key in its description and nowhere else.

## Decision

- Every model declares its grain in `meta.grain` and carries the `dh_grain` test on exactly those
  columns, with severity `error` and no `where`.
- Models under `models/marts/finance/` and every `fct_` model have an enforced dbt contract with a
  `data_type` for every column. Money (`*_usd`) is `decimal(18,2)`; instants (`*_at_utc`, `valid_from`,
  `valid_to`) are `timestamp`; months and weeks are `date`.
- Every incremental model sets `on_schema_change` explicitly.
- Models with periods carry `dh_no_overlap` (ADR 0006).

## Consequences

ducklint's `H3-*` rules check the declarations; `dbt build` enforces the contracts (a mismatch is
dbt's table of `column_name | definition_type | contract_type`) and runs the tests. A failing test
skips everything downstream of it. `bin/dh build` prints one line per failing house test.
