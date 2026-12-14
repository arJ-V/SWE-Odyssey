# DH-04: weekly active accounts too low, fall after nightly runs

## 1. Root causes

1. **The nightly run deletes stored events that are not the ones it loads.** `fct_product_events` is
   `delete+insert` keyed on `event_id` alone:
   `models/marts/core/fct_product_events.sql:5` `unique_key='event_id',`
   But Siskin's event id does not identify an event on its own. The model's own grain says so:
   `models/marts/core/_core__models.yml:77` `meta: {grain: [event_id, event_at_utc], ...}` and the
   full-build dedup `models/marts/core/fct_product_events.sql:44`
   `{{ dh_latest('events.event_id, events.event_at_utc', ...) }}`. So each nightly batch deletes every
   stored row that shares an id with a new event (another organization's event, or an older event)
   and inserts only the new one. Stored events disappear and the numbers fall after each nightly run.
   The Sunday backfill re-derives the window with the full-build branch (keyed on id and time), which
   brings them back (`dh/backfill.py:148-149`). Rows older than the window that were deleted this way
   cannot come back. ADR 0007 requires the key to be "the vendor's own identity of a record"
   (`docs/adr/0007-incremental-facts.md:21`).
2. **The nightly run filters on event time, not on arrival, so late events are lost until the
   backfill.** `models/marts/core/fct_product_events.sql:17`
   `and event_at_utc > (select max(event_at_utc) from {{ this }})`. An event that arrives after a later
   event was loaded is never read on a nightly run, so counts are low until Sunday. ADR 0007 requires
   filtering on `_drop_dt` with `late_window_days` of lookback (`docs/adr/0007-incremental-facts.md:18-20`;
   `dbt_project.yml:15` `late_window_days: 3`; reference `models/marts/core/fct_ticket_events.sql:17`).
3. **A nightly run does not give what a rebuild gives (dedup).** The dedup runs only on a full build
   (`models/marts/core/fct_product_events.sql:43` `{% if not is_incremental() %}`), so a nightly batch is
   not deduplicated. The rebuild also keeps the *earliest* delivery
   (`'events._drop_dt, events._batch_id'`, line 44), while `delete+insert` makes the latest delivery
   win on a nightly run. Both break ADR 0007's "deduplicates the batch" and "nightly = rebuild"
   (`docs/adr/0007-incremental-facts.md:22-24`, `docs/conventions.md:45-47`).
4. **The stored rows are already wrong, and the backfill as written cannot repair all of them.**
   Production holds rows that causes 1 and 2 deleted or never loaded. A stored-row repair must ship as a
   release step (`docs/adr/0008-release-steps.md:17-18`), and `releases/` holds no step. The backfill
   also re-derives only rows with an event time from the window's first day on:
   `dh/backfill.py:126` `... where {time_col} >= timestamp '{begin}'` and `dh/backfill.py:148`
   `delete from {relation} where {time_col} >= timestamp '{begin}'`. Events the window's files deliver
   for earlier days (late arrivals, re-deliveries) are never restored, even though "Siskin's files can
   still give it". Its time-based delete can also drop a row whose event time is in range but whose file
   has already expired: that row exists only in the warehouse.

## 2. The patch

- `models/marts/core/fct_product_events.sql`
  - `unique_key=['org_id', 'event_id', 'event_at_utc']`: an event's identity. It is the old grain plus
    the organization, so a new event never deletes another organization's or another time's event.
  - The incremental filter is now `_drop_dt >= max(_drop_dt) - late_window_days`, on arrival, as in
    `fct_ticket_events`.
  - The batch is always deduplicated, and the latest delivery wins
    (`_drop_dt desc, _batch_id desc, _file_row desc`), exactly as `delete+insert` resolves it on a nightly
    run. A nightly run on top of a correct state now equals the rebuild of the same files.
- `models/marts/core/_core__models.yml`: grain and `dh_grain` set to `[org_id, event_id, event_at_utc]`
  (ADR 0003: the grain matches the test), and the descriptions updated. Contract columns are unchanged,
  so `on_schema_change='fail'` is not triggered.
- `dh/backfill.py`: the re-derivation is now "everything the window's files give".
  - It takes the full-build rows that arrived from `begin` on, or happened from `begin` on.
  - It deletes the fact's rows that arrived from `begin` on (`_drop_dt`), plus any older row whose
    `unique_key` the files deliver again (matched via `rowid`). It inserts the re-derived rows.
  - Rows whose files are gone and that no file delivers again stay untouched.
  - The shrink guard, `--from`, `--force` and `--dry-run` are unchanged. A fact without `_drop_dt` falls
    back to the old event-time delete.
  - For `fct_ticket_events`, where Plover keeps every file, this is still a full re-derivation.
- `releases/0100_rederive_product_events.yml` (new): `op: backfill`, `fact: fct_product_events`,
  `phase: post`. It runs once on deploy, after the models are built with the new logic.
  - It restores every week as far back as the landing's files can give it.
  - It keeps the rows only production holds (no `--full-refresh`).
  - **Number:** I could not run `bin/dh releases`. 0100 is chosen to sit safely above the ledger. If the
    ledger is already at or above 0100, renumber the step above it.
- Docs: `docs/adr/0007-incremental-facts.md` and `docs/runbooks/nightly-runs.md` describe the backfill's
  new scope. `docs/vendors/siskin.md` records Siskin's identity and late or repeated delivery.

Not changed: the metric and mart logic (`mtr_active_accounts`, `mart_product__weekly_active`), the
staff, monitor and internal filters, and the catalog. The symptom (low after nightly runs, restored by
the backfill, which uses the same catalog, staging and metric) puts the fault in the incremental path only.

## 3. Confidence

- Cause 1 (key on `event_id`): **high** that it is the "fall after nightly runs, backfill restores"
  mechanism. It is the only path here that removes stored rows on a nightly run. **Medium** on the exact
  identity. I key on (org, id, time), a superset of the old grain, which is safe whether ids repeat
  across organizations or over time. It would double-count only if Siskin re-sent an event with a
  changed time, which the old rebuild already did and which would make numbers high, not low.
- Cause 2 (event-time filter): **high**. It contradicts ADR 0007 directly, and late events are lost
  until the backfill.
- Cause 3 (dedup, earliest vs. latest): **high** that it breaks nightly = rebuild. Medium that it changes
  the counts in the shipped data.
- Cause 4 (repair and backfill scope): **high** that a release step is needed. **Medium** on the
  backfill change. It depends on DuckDB accepting the `rowid in (select f.rowid ... join rederived ...)`
  delete, which is the usual DuckDB idiom. Risk: if Siskin replaced a window file with a shorter one,
  the shrink guard will refuse the release step and the deploy fails. That has to be looked at with
  `bin/dh drops`; I cannot see the drops.
- `dbt-duckdb` `delete+insert` with a list `unique_key`: medium-high (dbt-duckdb supports composite
  keys for this strategy).

## 4. What I would run to be sure

1. `bin/dh releases`: confirm 0100 is above the ledger, and renumber if not. `bin/dh status`: see the
   last nightly or backfill and the landing window.
2. Confirm the identity from the drops. If the first query returns rows, cause 1 is confirmed. If the
   second returns 0, the chosen key holds.
   ```
   bin/dh sql --drops "select event_id, count(distinct org_id) o, count(distinct event_ts_ms) t, count(*) n from read_parquet('siskin/events/*/*.parquet') where org_id <> 0 group by 1 having count(*) > 1 order by n desc limit 20"
   bin/dh sql --drops "select org_id, event_id, event_ts_ms, count(*) from read_parquet('siskin/events/*/*.parquet', filename=true) group by all having count(distinct filename) > 1 and count(distinct event_name) > 1 limit 20"
   ```
   Late arrivals (cause 2): compare `dt` with `event_ts_ms` per file. Rows with an event time well before
   the drop day confirm late delivery.
3. Rehearse the release on a copy (docs/runbooks/releases.md):
   ```
   mkdir -p .sandbox/prod && cp /srv/warehouse-prod/duckhouse.duckdb .sandbox/prod/duckhouse.duckdb
   DH_WAREHOUSE=$PWD/.sandbox/prod/duckhouse.duckdb bin/dh deploy --all     # applies 0100; the backfill line says rows replaced
   DH_WAREHOUSE=$PWD/.sandbox/prod/duckhouse.duckdb bin/dh deploy --all     # again: no steps pending, nothing changes
   bin/dh dev-warehouse --to .sandbox/rebuild/duckhouse.duckdb
   bin/dh diff .sandbox/prod/duckhouse.duckdb .sandbox/rebuild/duckhouse.duckdb marts.fct_product_events
   ```
   - Expect 0 rows only in the rebuild.
   - Expect the rows only in prod to be events whose files are gone (`_drop_dt` before the window's first
     day), and nothing from the window.
   - Compare `marts.mart_product__weekly_active` for the window's weeks the same way: it should match.
   - Older weeks must not drop below what production shows.
4. Nightly = rebuild: mirror the drops (`bin/dh drops mirror`), then add a new `dt=` partition with late
   events (old timestamps) and an event reusing an existing `event_id` for another org.
   - Run `bin/dh nightly` on the copy, then rebuild over the mirror and `bin/dh diff`.
   - Expect no difference in the window. The row with the reused id must not delete the stored one.
   - Run `bin/dh nightly` again: nothing changes. Run `bin/dh backfill`: nothing changes. On the old code
     the stored row would vanish (cause 1) and the late events would be missing (cause 2).
5. `bin/ducklint check` and `bin/dh build` must both pass, including the grain test on
   `[org_id, event_id, event_at_utc]`.

## 5. Files read

README.md, docs/architecture.md, docs/conventions.md, docs/ducklint.md, docs/adr/0001-0004, 0006, 0007,
0008, docs/metrics/definitions.md, docs/runbooks/nightly-runs.md, releases.md, sandbox-drops.md,
old-airflow-backfill.md, querying.md, new-vendor-feed.md, docs/vendors/siskin.md, plover.md,
rookbook.md, tallybird.md, dbt_project.yml, profiles.yml, ducklint.toml, .gitignore,
releases/README.md, bin/dh, bin/ducklint, dh/__init__.py, backfill.py, ops.py, release.py, deploy.py,
build.py, ledger.py, dev.py, cli.py, report.py, drops.py (first 60 lines), all macros/*.sql and
macros/_macros.yml, models/marts/core/fct_product_events.sql, fct_ticket_events.sql, dim_accounts.sql,
_core__models.yml, models/staging/siskin/*, models/staging/plover/stg_plover__ticket_events.sql,
models/staging/rookbook/stg_rookbook__accounts.sql, models/intermediate/int_accounts__current.sql,
models/metrics/mtr_active_accounts.sql, _metrics__models.yml, models/marts/product/*,
models/marts/exec/mart_exec__kpi_board.sql, models/marts/finance/mart_finance__account_health.sql (part),
models/exposures.yml, seeds/_seeds.yml, seeds/siskin_event_catalog.csv, tests/generic/dh_grain.sql.

Which files told me what:

- Cause 1: fct_product_events.sql, _core__models.yml, ADR 0007, dh/backfill.py.
- Cause 2: fct_product_events.sql, fct_ticket_events.sql, ADR 0007, dbt_project.yml.
- Cause 3: fct_product_events.sql, fct_ticket_events.sql, conventions C8, runbook nightly-runs.
- Cause 4: dh/backfill.py, dh/release.py, ADR 0007/0008, releases/README.md, runbooks.
