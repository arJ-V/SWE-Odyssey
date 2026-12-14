# ADR 0002: Vendor drops

Status: accepted (2025-03), amended 2025-11 (drop metadata)

## Context

Vendors drop files into a landing directory, one partition per day (`dt=YYYY-MM-DD`). Each writes time
its own way and has its own values for "nothing". DuckDB's CSV sniffer guesses types from the first
rows of the first file; a guess that held for months broke the night a vendor sent `N/A` in a numeric
column.

## Decision

- **Sources are files under the drop root.** Each source's `meta.external_location` starts with
  `{{ env_var('DH_DROPS_ROOT') }}` (finance's close: `DH_CLOSE_ROOT`), so the same project builds over
  any copy of the drops.
- **Types are ours.** CSV is read with `all_varchar=true`; JSON lines with `read_ndjson_objects`.
  Typing happens in staging, never in the sniffer.
- **Every column staging reads is declared** in the source YAML with `meta.kind` (`id`, `text`, `int`,
  `money_minor`, `money_usd`, `date`, `vendor_ts`, `flag`), and where it applies `meta.clock` and
  `meta.sentinels`.
- **Time.** A `vendor_ts` column is converted only by `to_utc_ts(column, '<clock>')` with the clock its
  source declares. Clocks live in the project variable `dh_clocks`: a zone and a format (`naive`
  wall-clock text, `iso` with an offset, `epoch_s`, `epoch_ms`).
- **Nothing.** A column with sentinels is used only inside `clean_sentinel(column, '<vendor>', '<kind>')`.
  The values live in `dh_sentinels`, by vendor and kind.
- **Drop metadata.** Every staging model selects `dh_drop_meta()`: `_drop_dt`, `_batch_id`,
  `_source_file`.
- **Revisions.** Where a vendor revises its documents (a `_revision` column), staging keeps each document
  once, as its latest revision has it, and declares that grain (ADR 0003), as `stg_tallybird__invoices`
  does.
- **No wall clock.** No model reads `current_date`, `now()` and the like; the business date is
  `dh_business_date()` (conventions C4).

## Consequences

ducklint's `H2-*` rules check the SQL against the declarations. They cannot check the declarations
against the data: which clock a vendor writes in and what it sends for "nothing" is learned from its
files, and declared.
