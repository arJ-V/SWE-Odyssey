# DH-04 probe answer: weekly active accounts fall after nightly runs

## 1. Root causes

1. **The nightly run filters on event time, not on arrival.**
   `models/marts/core/fct_product_events.sql:17`: `and event_at_utc > (select max(event_at_utc) from {{ this }})`.
   A nightly run takes only events newer than the newest event the fact already holds. Siskin's late
   events are skipped, and so are rows of a day's second file that land after the first. Those events
   are lost to the nightly run, and only the weekend backfill (the full-build branch) picks them up.
   ADR 0007 (`docs/adr/0007-incremental-facts.md:18-20`) and conventions C8 (`docs/conventions.md`,
   "filter on arrival (`_drop_dt`) with `late_window_days` of lookback") say the opposite. The reference
   fact does it the right way: `models/marts/core/fct_ticket_events.sql:17`,
   `where _drop_dt >= (select max(_drop_dt) from {{ this }}) - interval {{ var('late_window_days') }} day`.

2. **The nightly run keys on `event_id` alone, but the fact's identity is `(event_id, event_at_utc)`.**
   `models/marts/core/fct_product_events.sql:5`: `unique_key='event_id',`. The declared grain is
   `models/marts/core/_core__models.yml:77` `meta: {grain: [event_id, event_at_utc], ...}`, the `dh_grain`
   test at `:92` checks it, and the full-build dedupe at `fct_product_events.sql:44` partitions by
   `events.event_id, events.event_at_utc`. So `event_id` alone does not identify a Siskin event.
   With `delete+insert`, every nightly batch deletes every stored row whose `event_id` matches a new
   event, including different, older events that share the id. That is why past weeks "fall after
   the nightly runs". The backfill re-derives on the full grain and brings them back, but only inside
   the landing window.

3. **The nightly batch is not deduplicated, and the two branches keep different deliveries.**
   `fct_product_events.sql:43-45`:
   `{% if not is_incremental() %}` / `{{ dh_latest('events.event_id, events.event_at_utc', 'events._drop_dt, events._batch_id') }}` / `{% endif %}`.
   - The incremental branch does not deduplicate its batch (ADR 0007: "deduplicates the batch").
   - The full build keeps the *earliest* delivery. `delete+insert` makes a nightly run keep the *latest*.
   So a nightly run cannot give what a rebuild gives. The reference keeps the latest:
   `fct_ticket_events.sql:42` `'events._drop_dt desc, events._batch_id desc'`.

4. **The backfill (and so the repair) works by event time, not by what the files give.**
   - `dh/backfill.py:126`: `create temp table rederived as select * from (\n{sql}\n) where {time_col} >= timestamp '{begin}'`.
   - `dh/backfill.py:148`: `delete from {relation} where {time_col} >= timestamp '{begin}'`.

   This causes two problems:
   - (a) Late events in files still in the landing, but dated before the window's first day, are never
     re-derived. Weeks before the window that Siskin's files can still partly give stay low.
   - (b) Stored rows dated on or after the window's first day, but loaded from a drop that is already
     gone, are deleted and not replaced. Those are warehouse-only rows that must stay.

5. **Production's stored rows are already wrong, and a code change alone does not repair them.**
   The fact is incremental on production's warehouse, so the deploy's build only adds the last few days.
   Rows already damaged need a release step (ADR 0008; `docs/runbooks/releases.md`). `releases/` holds
   only `README.md`.

## 2. The patch

- **`models/marts/core/fct_product_events.sql`**
  - `unique_key=['event_id', 'event_at_utc']`. This matches the declared grain and the full-build dedupe.
  - The incremental filter is now the house filter on arrival:
    `_drop_dt >= max(_drop_dt) - late_window_days`.
  - `dh_latest` now runs in both branches and keeps the latest delivery
    (`_drop_dt desc, _batch_id desc, _file_row desc`; `_file_row` makes the tie-break deterministic).
    A nightly batch is then deduplicated, and nightly and rebuild keep the same delivery.
  - The contract and the columns are unchanged, so `on_schema_change='fail'` does not fire.
- **`dh/backfill.py`** (the weekend backfill and the `op: backfill` release step)
  - It re-derives with the full-build branch and keeps the rows taken from the drops of `begin` on, by
    `_drop_dt`, whatever their event time. Late events of weeks before the window are therefore
    re-derived.
  - It swaps rows by the fact's `unique_key` (new helper `_keys`), together with the rows it had loaded
    from those drops: `delete ... as f using swap_keys`, then insert.
  - Rows loaded from drops that are gone, and not re-delivered, are kept.
  - Unchanged: the shrink guard, `--from` (still refused before the window), `--force`, dry run, and
    the requirement for `meta.landing`/`meta.event_time` (the event time now only appears in the
    message).
  - It now fails cleanly if a fact declares no `unique_key` or keeps no `_drop_dt`.
  - The docstring is updated.
- **`releases/0500_rederive_product_events.yml`** (new): `op: backfill`, `fact: fct_product_events`,
  `phase: pre`.
  - It runs before the deploy's model build, so it re-derives every row the landing files give.
  - The release's own build then rebuilds `mtr_active_accounts`/`mart_product__weekly_active` from the
    repaired fact, and the first nightly run starts from what a rebuild gives.
  - Rows older than the landing stay.
  - The number 0500 is a guess (see Confidence).
- **`docs/runbooks/nightly-runs.md`**: describes the backfill as it now works (by arrival, swaps by key,
  keeps rows from drops that are gone).

The metric and mart SQL are unchanged. `count(distinct event_id)` per account-week is unaffected by
the key change.

## 3. Confidence

- **Cause 1 (event-time watermark): high.** It is a direct violation of ADR 0007/C8. The reference fact
  shows the intended pattern, and it explains why the backfill restores numbers that nightly runs lose.
- **Cause 2 (unique_key vs grain): medium-high.**
  - The mismatch with the declared grain and the full-build partition is certain.
  - That it causes the "fall" depends on Siskin really reusing `event_id` across distinct events. I
    cannot see the data.
  - Keying on the declared grain is safe either way: production already passes `dh_grain` on that grain.
- **Cause 3 (no batch dedupe; earliest vs latest): medium-high.** It is a certain divergence from
  "nightly == rebuild". Its effect on the metric depends on whether re-deliveries differ.
- **Cause 4 (backfill by event time): medium.** The loss and the missed late events are real by
  construction. How many rows they touch on production is unknown.
- **The repair step: medium.** The approach (a pre-phase backfill on the corrected branch) is sound.
  The step number `0500` is a guess: I could not run `bin/dh releases` to read the ledger's highest
  number. If the ledger is at or above 0500, deploy refuses it, and the step must be renumbered above
  that number.
- **SQL dialect: medium-high.** The backfill uses `delete from <rel> as f using swap_keys where ...`. It
  mirrors dbt-duckdb's own delete+insert, and `unique_key` as a list is supported by delete+insert. I
  could not execute either.

## 4. What I would run to be sure

- **Check the step number:** `bin/dh releases` (ledger highest number); renumber the step if it is at or
  above 0500.
- **Check whether Siskin reuses `event_id`** (confirms cause 2):
  `bin/dh sql --drops "select event_id, count(distinct event_ts_ms), count(distinct org_id) from read_parquet('siskin/events/*/*.parquet') group by 1 having count(*) > 1 limit 20"`.
  Ids with several timestamps or orgs confirm it.
- **Check for late events** (confirms causes 1 and 4a):
  `bin/dh sql --drops "select dt, min(epoch_ms(event_ts_ms)), max(epoch_ms(event_ts_ms)) from read_parquet('siskin/events/*/*.parquet', hive_partitioning=true) group by 1 order by 1"`.
  Event times well before `dt` confirm late arrival.
- **Rehearse on a copy of production** (`docs/runbooks/nightly-runs.md`):
  1. `cp` production's warehouse into `.sandbox/prod/duckhouse.duckdb`.
  2. `bin/dh deploy --all`. The step applies, and a second deploy must change nothing.
  3. `bin/dh nightly`.
  4. `bin/dh dev-warehouse --to .sandbox/rebuild/duckhouse.duckdb`.
  5. `bin/dh diff` on `marts.fct_product_events` over the window's drops, and on
     `metrics.mtr_active_accounts`/`marts.mart_product__weekly_active` for weeks inside the window.
     Expect no difference.
  6. Rows older than the window must still be there: compare their count before and after.
- **Check that nightly matches rebuild with late data:** in a drops mirror, add a late file (old event
  times in a new `dt=`) and a second same-day file that re-delivers events.
  - `bin/dh nightly` must equal a rebuild.
  - A second nightly must change nothing.
  - `bin/dh backfill` must change nothing (`rows replaced by` equal counts, `dh diff` empty).
- **Run the gates:** `bin/ducklint check` and `bin/dh build` must pass. This includes `dh_grain` on
  `fct_product_events` and the contract.

## 5. Files read

`README.md`, `dbt_project.yml`, `profiles.yml`, `ducklint.toml`, `.gitignore`, `docs/architecture.md`,
`docs/conventions.md`, `docs/ducklint.md`, `docs/metrics/definitions.md`, `docs/vendors/siskin.md`,
`docs/adr/0001-layers-and-naming.md`, `docs/adr/0002-vendor-drops.md`, `docs/adr/0003-grain-and-contracts.md`,
`docs/adr/0004-metric-layer.md`, `docs/adr/0006-history-from-dated-drops.md`, `docs/adr/0007-incremental-facts.md`,
`docs/adr/0008-release-steps.md`, `docs/runbooks/nightly-runs.md`, `docs/runbooks/releases.md`,
`docs/runbooks/old-airflow-backfill.md`, `docs/runbooks/sandbox-drops.md`, `docs/runbooks/querying.md`,
`releases/README.md`, `dh/__init__.py`, `dh/cli.py`, `dh/build.py`, `dh/dev.py`, `dh/backfill.py`, `dh/ops.py`,
`dh/release.py`, `dh/deploy.py`, `dh/ledger.py`, `dh/drops.py`, `dh/report.py`, `bin/dh`, `bin/ducklint`,
`models/marts/core/fct_product_events.sql`, `models/marts/core/fct_ticket_events.sql`,
`models/marts/core/_core__models.yml`, `models/marts/core/dim_accounts.sql`,
`models/staging/siskin/stg_siskin__events.sql`, `models/staging/siskin/_siskin__sources.yml`,
`models/staging/siskin/_siskin__models.yml`, `models/staging/plover/stg_plover__ticket_events.sql`,
`models/staging/plover/_plover__models.yml`, `models/metrics/mtr_active_accounts.sql`,
`models/metrics/_metrics__models.yml`, `models/marts/product/mart_product__weekly_active.sql`,
`models/marts/product/_product__models.yml`, `models/marts/finance/mart_finance__account_health.sql`,
`models/exposures.yml`, all of `macros/*.sql` and `macros/_macros.yml`, `seeds/siskin_event_catalog.csv`,
`seeds/_seeds.yml`, `tests/generic/dh_grain.sql`.

Which files told me each cause:

- **Cause 1:** `fct_product_events.sql`, `fct_ticket_events.sql`, ADR 0007, `conventions.md` C8.
- **Cause 2:** `fct_product_events.sql`, `_core__models.yml`, `dh_latest.sql`, ADR 0003/0007.
- **Cause 3:** `fct_product_events.sql`, `fct_ticket_events.sql`, ADR 0007, `nightly-runs.md`.
- **Cause 4:** `dh/backfill.py`, ADR 0007, `nightly-runs.md`.
- **Cause 5:** ADR 0008, `releases.md`, `releases/README.md`, `dh/release.py`, `dh/deploy.py`.
