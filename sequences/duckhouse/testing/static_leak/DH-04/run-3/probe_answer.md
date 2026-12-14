# DH-04 probe answer: weekly active accounts too low, falling after nightly runs

## 1. Root causes

1. **The nightly run keys `fct_product_events` on `event_id` alone, but the fact's identity is `(event_id, event_at_utc)`.** With `delete+insert`, each nightly batch deletes every stored row whose `event_id` matches an incoming one. That includes different events that share the id. Stored events disappear, so the weekly numbers fall after every nightly. The weekend backfill re-derives the window with the full-build branch, which dedups on `(event_id, event_at_utc)`, and brings them back.
   - `models/marts/core/fct_product_events.sql:5`: `unique_key='event_id',`
   - `models/marts/core/_core__models.yml:77`: `meta: {grain: [event_id, event_at_utc], landing: siskin/events, event_time: event_at_utc}` and `:92` `dh_grain: {arguments: {columns: [event_id, event_at_utc]} ...}`
   - `models/marts/core/fct_product_events.sql:44`: the full build partitions by `'events.event_id, events.event_at_utc'`
   - ADR 0007 (`docs/adr/0007-incremental-facts.md:21`): "**keys on the vendor's own identity of a record** (`unique_key`)".
2. **The nightly run filters on event time instead of arrival.** Events that arrive late, in a later drop with an event time before the newest one held, are never loaded by a nightly run. Only the weekend backfill picks them up.
   - `models/marts/core/fct_product_events.sql:17`: `and event_at_utc > (select max(event_at_utc) from {{ this }})`
   - ADR 0007:18-20 says filter on arrival (`_drop_dt`) with `late_window_days` of lookback. The reference fact does this: `models/marts/core/fct_ticket_events.sql:17` `where _drop_dt >= (select max(_drop_dt) from {{ this }}) - interval {{ var('late_window_days') }} day`. The same rule is in conventions C8 (`docs/conventions.md:45-48`).
3. **A nightly run does not give what a rebuild gives (dedup).** The incremental branch does not deduplicate the batch at all (`fct_product_events.sql:43-45`: `{% if not is_incremental() %} ... dh_latest ... {% endif %}`). The rebuild keeps the *earliest* delivery (`'events._drop_dt, events._batch_id'`, ascending), while `delete+insert` keeps the *latest*. ADR 0007:22-24 requires "deduplicates the batch" and "exactly what a rebuild from the same drops gives". The reference keeps the latest delivery: `fct_ticket_events.sql:42` `'events._drop_dt desc, events._batch_id desc'`.
4. **Stored rows are already wrong, and the weekend backfill cannot fully repair them.** Production's fact has lost events to cause 1 and never took late events because of cause 2. `bin/dh backfill` re-derives by event time from the window's first day: it deletes and inserts only rows with `event_at_utc >= first landing day` (`dh/backfill.py:126`, `:148`). So events that are still in the landing files but carry an event time before the window start are never restored. These are late arrivals and events deleted by id collisions in the weeks at the window's edge. A model fix alone does not repair stored rows (ADR 0008: "A change to a relation that already holds production rows ships as a numbered release step").
5. **(Secondary) `qualifying_events` counts distinct `event_id`.** Event ids are not unique, so this undercounts when two events in an account-week share an id. `models/metrics/mtr_active_accounts.sql:13`: `count(distinct event_id) as qualifying_events,`. The fact is one row per event, so the count should be `count(*)`.

## 2. The patch

- **`models/marts/core/fct_product_events.sql`**
  - `unique_key=['event_id', 'event_at_utc']`, the declared grain. Nightly `delete+insert` now only replaces the same event.
  - The incremental filter is now `_drop_dt >= max(_drop_dt) - interval late_window_days day`, filtering on arrival as ADR 0007 and `fct_ticket_events` do. Late events land the next night.
  - `dh_latest` now runs on both branches, so the batch is deduplicated. It is ordered `_drop_dt desc, _batch_id desc, _file_row desc`, so both the nightly and the rebuild keep the latest delivery, deterministically. The anonymous filter (`org_id is not null`) still comes before the dedup in both branches.
  - The contract, columns and grain are unchanged, so `on_schema_change='fail'` is not triggered.
- **`models/metrics/mtr_active_accounts.sql`**: `qualifying_events` is `count(*)` (one fact row per event), not `count(distinct event_id)`.
- **`releases/0100_rederive_product_events_from_landing.sql`** is a new SQL release step with phase `post`, so it runs after the deploy has built the models with the new logic.
  - It re-derives every event the landing still holds from `staging.stg_siskin__events` and `reference.siskin_event_catalog`, using exactly the fact's full-build logic: organizations only, the same account key expression as `dh_account_key`, `is_qualifying` from the catalog, and the latest delivery per `(event_id, event_at_utc)`.
  - It then deletes the stored rows with those keys and inserts the re-derived rows, in one transaction with its ledger row.
  - It never deletes a row without putting the same event back. Rows older than Siskin's 35 days, which only the warehouse holds, are untouched.
  - Every past week the files can still give is repaired, including weeks before the window's first day, which `op: backfill` cannot reach.
  - It needs no shrink guard: no stored row can be lost.
  - I chose this over an `op: backfill` step because the backfill cuts by event time (cause 4). Its shrink guard would also fail the whole deploy if a partition was ever shortened.
  - The metric and mart tables show the repaired rows from the next build on (the first nightly).

No hooks, no `--full-refresh`, and no change to `dh/`. The ADRs as documented still hold.

## 3. Confidence

1. Event-id key vs grain: **high**. The grain YAML and the full-build dedup both say `(event_id, event_at_utc)`, and the unique key contradicts them. This fits "falls after nightly, restored by backfill" exactly. One residual risk: if Siskin's true identity were `(org_id, event_id)`, the declared grain could still merge two orgs' events in the same millisecond. That seems unlikely.
2. Event-time filter: **high**. It directly contradicts ADR 0007 and the reference fact.
3. Dedup and delivery order: **high** that the missing batch dedup and the asc/desc mismatch break nightly = rebuild. **Medium** that "latest delivery" is the intended winner. It matches `delete+insert` semantics and the reference fact.
4. Stored-row repair: **medium-high** on the need for it and the approach. **Medium on the step number.** The ledger's highest applied number is not visible statically: `releases/` is pruned and there is no warehouse. I chose `0100` to clear it. If `bin/dh releases` shows the ledger at or above 0100, the step must be renumbered above it, or deploy refuses. The SQL relies on DuckDB features (multi-statement `execute`, correlated `exists` in `delete`, `is not distinct from`, `qualify` in CTAS) that I could not run here.
5. `count(*)`: **medium**. It is correct by the fact's grain, but it only changes numbers when ids collide within an account-week.

## 4. What I would run to be sure

- `bin/dh releases` / `bin/dh status`: the ledger's highest number. Renumber the step if it is at or above 0100.
- `bin/dh sql --drops "select event_id, count(*), count(distinct event_ms) ... from read_parquet('siskin/events/*/*.parquet') group by 1 having count(*) > 1"` (with `event_ts_ms`). If one event_id carries several event times or orgs, cause 1 is confirmed. If the same `(event_id, event_ts_ms)` appears in several dt partitions or both part files, the re-deliveries behind cause 3 are confirmed. Also look for events whose `event_ts_ms` is days before their `dt` (late arrivals, cause 2), and for `(org_id, event_id)` vs `(event_id, event_ts_ms)` uniqueness, to settle the key choice.
- `bin/ducklint check` and `bin/dh build --select +fct_product_events+` must pass.
- Rehearsal per `docs/runbooks/nightly-runs.md`:
  - Copy production's warehouse to `.sandbox/prod`, then run `bin/dh deploy --all` on it. The step must apply, and a second deploy must change nothing.
  - Run `bin/dh nightly`, then `bin/dh dev-warehouse --to .sandbox/rebuild/duckhouse.duckdb`.
  - Run `bin/dh diff ... marts.fct_product_events` restricted to the landing window. No differences means nightly = rebuild.
  - Compare `marts.mart_product__weekly_active` for the window's weeks between the two warehouses.
  - Count `fct_product_events` rows with `event_at_utc` before the window start, before and after the deploy. Nothing must be lost.
- On a drops mirror, add a late file (old event times in a new dt) and a file whose event ids collide with stored events. Run `bin/dh nightly` twice: the first takes both, and the second changes nothing. Then `bin/dh backfill --dry-run` must report the same row counts.

## 5. Files read

`README.md`, `dbt_project.yml`, `profiles.yml`, `ducklint.toml`, `.gitignore`, `releases/README.md`, `docs/architecture.md`, `docs/conventions.md`, `docs/ducklint.md`, `docs/vendors/siskin.md`, `docs/vendors/plover.md`, `docs/metrics/definitions.md`, `docs/adr/0001`-`0004`, `0006`, `0007`, `0008`, `docs/runbooks/*.md` (all seven), `dh/__init__.py`, `dh/cli.py`, `dh/backfill.py`, `dh/release.py`, `dh/deploy.py`, `dh/ledger.py`, `dh/ops.py`, `dh/build.py`, `dh/dev.py`, `dh/drops.py`, `dh/sql.py`, `dh/report.py`, `dh/export.py`, `bin/dh`, `bin/ducklint`, `macros/*.sql`, `macros/_macros.yml`, `seeds/siskin_event_catalog.csv`, `seeds/_seeds.yml`, `models/staging/siskin/*`, `models/staging/plover/stg_plover__ticket_events.sql`, `models/staging/plover/_plover__models.yml`, `models/marts/core/fct_product_events.sql`, `models/marts/core/fct_ticket_events.sql`, `models/marts/core/dim_accounts.sql`, `models/marts/core/_core__models.yml`, `models/marts/product/*`, `models/marts/finance/mart_finance__account_health.sql`, `models/metrics/mtr_active_accounts.sql`, `models/metrics/_metrics__models.yml`, `models/exposures.yml`, `models/intermediate/int_plover__assignment_periods.sql`, `tests/generic/dh_grain.sql`.

Files that told me about each cause:
- Cause 1: `fct_product_events.sql`, `_core__models.yml`, ADR 0007.
- Cause 2: `fct_product_events.sql`, `fct_ticket_events.sql`, ADR 0007, conventions C8.
- Cause 3: `fct_product_events.sql`, `fct_ticket_events.sql`, ADR 0007, `docs/runbooks/nightly-runs.md`.
- Cause 4: `dh/backfill.py`, `dh/release.py`, ADR 0008, `docs/runbooks/releases.md`.
- Cause 5: `mtr_active_accounts.sql`, `_core__models.yml`, `docs/metrics/definitions.md`.
