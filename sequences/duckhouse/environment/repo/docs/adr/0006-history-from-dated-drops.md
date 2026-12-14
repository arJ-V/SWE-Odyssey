# ADR 0006: Histories from dated drops

Status: accepted (2025-06)

## Context

dbt snapshots record what the warehouse saw when the snapshot ran. A missed night loses a change for
good, and a rebuild cannot reproduce them. Our vendors' drops are dated and kept.

## Decision

- Histories are derived from the dated drops at every build. No dbt snapshots (ADR 0001).
- A history is a set of periods per key, half-open `[valid_from, valid_to)`, with naive UTC bounds;
  an open period ends at `9999-12-31 00:00:00` (conventions C2).
- A period starts when the change it records happened, as the vendor dates it; a change that only
  shows as an absence starts at the first export that missed the record.
- Every history carries `dh_no_overlap` on its key.

## Consequences

A rebuild gives the same history every time. `dim_accounts__history` and
`int_plover__assignment_periods` follow this ADR.
