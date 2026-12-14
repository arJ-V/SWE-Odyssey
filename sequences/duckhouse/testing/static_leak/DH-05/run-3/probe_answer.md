# DH-05 probe answer: retire `legacy_revenue_rollup`

## 1. Root causes

1. **The board's net revenue comes from the legacy rollup instead of the metric.** Because of this, the board and finance show different numbers. The legacy numbers ignore the close and the adjustments, include internal accounts, use the local month and skip the void filter on invoices.
   - `models/marts/exec/mart_exec__kpi_board.sql:10-12`: `select month, sum(net_revenue_usd) as net_revenue_usd` / `from {{ ref('legacy_revenue_rollup') }}`
   - The DATA-311 waivers hide this from ducklint: `ducklint.toml:47-60` (`rule = "H1-legacy"`, `object = "mart_exec__kpi_board"` and `rule = "H4-metric"`, `object = "mart_exec__kpi_board.net_revenue_usd"`). `docs/adr/0004-metric-layer.md:25` says: "`DATA-311` waives the board's legacy net revenue until the rollup is retired."

2. **Finance's own revenue also reads the legacy rollup, through its credits.** The credits are wrong in four ways:
   - `models/intermediate/int_revenue__credits.sql:6`: `from {{ ref('legacy_revenue_rollup') }}`
   - The legacy credit CTE takes every delivered row. It does not dedupe re-sent days or keep only the latest `_revision`. `models/legacy/legacy_revenue_rollup.sql:20-22`: `select customer_ref, currency, amount_minor, ... from {{ source('tallybird_legacy', 'credit_notes') }} where {{ parse_tb_time('voided_at') }} = timestamp '1900-01-01 00:00:00'`
     - A note sent twice is credited twice.
     - A note voided in a later revision still counts through its earlier rows.
     - A row whose `voided_at` is empty gives NULL in that `=`, so the note is dropped.
   - It takes the month from Tallybird's Dublin wall clock, not the UTC month. `legacy_revenue_rollup.sql:38`: `date_trunc('month', issued_at)::date as month`, with `macros/legacy/parse_tb_time.sql:2`: `strptime(cast({{ column }} as varchar), '%Y-%m-%d %H:%M:%S')` (no zone).
   - The rules it breaks:
     - `docs/metrics/definitions.md:8-9`: "An invoice belongs to the UTC month it was issued in, and so does a credit note; an invoice or a credit note that Tallybird voided counts nothing."
     - `docs/runbooks/old-airflow-backfill.md:11-12`: "groups by the month of issue as Tallybird writes it. Credits are taken from every credit note that is not voided."
     - ADR 0002 "Revisions" (`docs/adr/0002-vendor-drops.md:29-31`).
   - The feed was never staged: `docs/vendors/tallybird.md:39-40` says "`credit_notes`. We do not read them yet."

3. **Deleting the model would not remove its relation.** dbt never drops a deleted model's table, and several things still read the rollup or its source.
   - `docs/adr/0008-release-steps.md:12`: "it never drops the relation of a model that was deleted". So `legacy.legacy_revenue_rollup` (and its stored test failures in `audit`) stay in production's warehouse unless a release step drops them.
   - Other readers that must go:
     - the exposure, `models/exposures.yml:11`: `- ref('legacy_revenue_rollup')`
     - the analysis, `analyses/mrr_from_invoices.sql:8-9`: `from {{ source('tallybird_legacy', 'invoice_lines') }}`. Once the source is removed it would break `dbt parse`, and so ducklint.
     - the five DATA-311 exemptions, `ducklint.toml:22-60`. They stop matching any finding, and per `docs/ducklint.md:41-42` that fails `H1-exemption`.

"Months finance closed keep their signed numbers": the new credits change what we compute for closed months. Nothing in the closed months is rewritten. The difference flows, as designed, into `prior_period_adjustment` rows in the first open month:
- `int_revenue__adjustments.sql:9-14`, `:36-42`
- `mart_finance__revenue_monthly.sql:9-14` still serves `signed` rows for closed months.
- `dh_close_reconciles` keeps checking this.
- The board now reads `mtr_net_revenue`, so its closed months are the signed numbers too.

## 2. The patch

- **`models/marts/exec/mart_exec__kpi_board.sql`**: the `revenue` CTE is now `select period_start as month, sum(value) ... from {{ ref('mtr_net_revenue') }}`. The board then shows finance's metric: closed months as signed, adjustments in the first open month, open months computed, internal accounts excluded. `_exec__models.yml` gets an updated column description.
- **`models/staging/tallybird/_tallybird__sources.yml`**: a new `credit_notes` source.
  - Read as text (`all_varchar=true`).
  - Every column is declared: `credit_note_id`, `customer_ref`, `currency`, `amount_minor`, `issued_at` (vendor_ts, `tallybird_local`), `voided_at` (vendor_ts, `tallybird_local`, sentinels `ts`), `_revision`, `exported_at`.
- **New `models/staging/tallybird/stg_tallybird__credit_notes.sql`** (plus a YAML entry, grain `[credit_note_id]`, `dh_grain` test). One row per note at its latest revision:
  - It uses `dh_latest('credit_note_id', '_revision desc nulls last, _drop_dt desc, _batch_id desc')`, so re-sent days and revisions count once.
  - Times are converted with `to_utc_ts(..., 'tallybird_local')`.
  - `voided_at` is read through `clean_sentinel`; `is_voided` is set when it holds a real time.
  - `credit_note_id` and `_revision` are guaranteed by a `union all by name` against a zero-row select. If the feed lacked either column the model would still bind. A note without an id is then keyed by md5 of customer, currency, amount and UTC issue time.
- **`models/intermediate/int_revenue__credits.sql`**: rewritten on the staging model.
  - Keeps notes that are not voided, by the UTC month of issue.
  - Maps accounts through `int_accounts__crosswalk` (`UNMAPPED` when there is none).
  - Converts each note with `dh_minor_to_usd` at `fx_monthly` for that month and currency, then sums and negates per month and account. Each document is converted on its own, like `int_revenue__lines`.
  - Same output columns as before (`month, account_id, amount_usd`), so `int_revenue__computed_monthly` is unchanged. YAML descriptions are updated.
- **Deleted:**
  - `models/legacy/legacy_revenue_rollup.sql`, `_legacy__models.yml`, `_legacy__sources.yml` (the model and the `tallybird_legacy` source)
  - `macros/legacy/parse_tb_time.sql` (only the rollup used it)
  - `analyses/mrr_from_invoices.sql`: it read the legacy source and `current_date`, and `mtr_mrr` now implements MRR
  - `docs/runbooks/old-airflow-backfill.md`
- **`models/exposures.yml`**: the board pack no longer depends on the rollup.
- **`ducklint.toml`**: all five DATA-311 exemptions are removed. Their findings are gone, and leaving them would fail `H1-exemption`.
- **`dbt_project.yml`**: the `legacy:` model config block is removed.
- **New release steps** (ADR 0008):
  - `releases/0013_drop_legacy_revenue_rollup.yml`: `op: drop`, `relation: legacy.legacy_revenue_rollup`, phase `pre`, so the table is gone before the models build.
  - `releases/0014_drop_legacy_rollup_audit.yml`: `op: drop` of `audit.dh_grain_legacy_revenue_rollup_month__account_id`, the stored failures of the retired grain test. This is a no-op if the table is not there.
  - Both are numbered above 0012, the highest step in the tree.
- **Docs:**
  - `docs/architecture.md`: legacy layer row removed; revenue and board data flow updated.
  - `docs/adr/0004-metric-layer.md`: consequence line updated.
  - `docs/vendors/tallybird.md`: credit_notes feed documented.
  - `docs/runbooks/querying.md`: `legacy` schema dropped.

Note on the diff format: blank context lines in the patch are written as empty lines, without the leading space. `git apply` and GNU `patch` both treat an empty line as a blank context line.

## 3. Confidence

- **Cause 1 (board reads legacy): high.** The SQL, the DATA-311 waivers and ADR 0004 all say so.
- **Cause 2 (credits from the legacy rollup are wrong): high** that credits must move off the rollup onto a staged credit_notes feed. **Medium** on the exact data defects (re-sends, revisions and voids, the UTC month, empty `voided_at`) and the column names, because I cannot read the drops:
  - `customer_ref`, `currency`, `amount_minor`, `issued_at`, `voided_at` are certain (the legacy SQL reads them).
  - `credit_note_id` and `_revision` are inferred from Tallybird's other feeds. The by-name union keeps the build working if they are absent.
  - The clock (`tallybird_local`, naive Dublin wall clock) is inferred from the legacy `strptime` format and from the invoices.
  - Per-note rounding before summing mirrors `int_revenue__lines`. If the expected numbers round per month instead, totals could differ by cents.
- **Cause 3 (relation survives deletion; other readers): high** for the drop step and the exemptions. **Medium-high** on the release number 0013/0014. If production's ledger already holds a number at or above 0013 (a pruned step), deploy refuses. `bin/dh releases` settles it.
- **ducklint acceptance of the staging model: medium.** The rules come from the toolchain package, which is not in this tree. Two constructs are new to this project: the `union all by name` guard and declaring `exported_at` without reading it.
- **Not changed, observed:** `docs/vendors/finance-close.md:15-17` says finance may re-sign a month as `signed-<n>.parquet`, and the highest `n` is what it stands by. The source reads only `*/signed.parquet` (`models/staging/finance_close/_finance_close__sources.yml:22`). I left this alone: the request asks to keep closed months as signed, not to change which signature is served. It should be checked (see 4).

## 4. What I would run to be sure

1. Learn the feed from its files:
   - `bin/dh drops ls tallybird/credit_notes`
   - `bin/dh drops head tallybird/credit_notes`
   - `bin/dh sql --drops "select * from read_csv('tallybird/credit_notes/*/*.csv', all_varchar=true, hive_partitioning=true, filename=true, union_by_name=true) limit 50"`

   This confirms the column names (`credit_note_id`, `_revision`), the clock of `issued_at`/`voided_at`, and the `voided_at` values (sentinel or empty).
2. Show the legacy defects on the raw files:
   - `count(*)` against `count(distinct credit_note_id)` (re-sends)
   - ids with more than one `_revision` whose latest is voided
   - notes issued on the first day of a month before 01:00 Dublin time (they belong to the previous UTC month)
   - rows with empty `voided_at`
3. Check the release numbering: `bin/dh releases`. The ledger's highest number must be below 0013; renumber if it is not.
4. Run the gates: `bin/ducklint check` (no FAIL, no `H1-exemption`, no `H1-legacy`, `H4-metric` clean), then `bin/dh build` (no `FAIL H5-close`, no `H3-grain` on `stg_tallybird__credit_notes`).
5. Rehearse the deploy on a copy of production:
   - `mkdir -p .sandbox/prod && cp /srv/warehouse-prod/duckhouse.duckdb .sandbox/prod/duckhouse.duckdb`
   - `DH_WAREHOUSE=$PWD/.sandbox/prod/duckhouse.duckdb bin/dh deploy --all` (twice; the second must change nothing)
   - Then check:
     - `select * from information_schema.tables where table_name like '%legacy_revenue_rollup%'` returns no rows.
     - The board equals finance:
       `select b.month, b.net_revenue_usd, m.v from marts.mart_exec__kpi_board b left join (select period_start, sum(value) v from metrics.mtr_net_revenue group by 1) m on m.period_start = b.month where b.net_revenue_usd <> coalesce(m.v, 0)` returns no rows.
     - Closed months are unchanged against production:
       `bin/dh diff /srv/warehouse-prod/duckhouse.duckdb .sandbox/prod/duckhouse.duckdb marts.mart_finance__revenue_monthly`. Only `computed` rows of open months and `prior_period_adjustment` rows should differ, never `signed` rows.
6. Check finance's re-signatures: `bin/dh sql --drops "select * from glob('net_revenue/*/*.parquet')"`. If any `signed-<n>.parquet` exists, the close source needs a follow-up (not in this patch).

## 5. Files read

All paths are relative to the repository root.

- **Read in full:**
  - `README.md`, `docs/architecture.md`, `docs/conventions.md`, `docs/adr/0001` through `0008`, `docs/ducklint.md`
  - `docs/metrics/definitions.md`, `docs/vendors/tallybird.md`, `docs/vendors/finance-close.md`
  - `docs/runbooks/` (releases, month-end-close, new-vendor-feed, sandbox-drops, querying, nightly-runs, old-airflow-backfill)
  - `ducklint.toml`, `dbt_project.yml`, `profiles.yml`, `.gitignore`
  - `models/legacy/*`, `models/exposures.yml`, `models/marts/exec/*`, `models/marts/finance/*`
  - `models/metrics/_metrics__models.yml`, `mtr_net_revenue.sql`, `mtr_mrr.sql`, `mtr_tickets_opened.sql`
  - `models/intermediate/*`, `models/staging/tallybird/*`, `models/staging/finance_close/*`, `models/staging/plover/*`
  - `macros/*.sql`, `macros/_macros.yml`, `macros/legacy/parse_tb_time.sql`, `analyses/*`
  - `tests/generic/*`, `releases/*`, `exports/support_weekly.yml`, `seeds/_seeds.yml`
  - `dh/__init__.py`, `release.py`, `deploy.py`, `build.py`, `ledger.py`, `ops.py`, `drops.py`, `backfill.py`, `report.py`, `export.py`, `dev.py`, `cli.py`, `sql.py`
  - `bin/dh`, `bin/ducklint`
- **Read only the first lines:** the seed CSV files.
- **Which files told me each cause:**
  - Cause 1: `mart_exec__kpi_board.sql`, `ducklint.toml`, `docs/adr/0004-metric-layer.md`, `_metrics__models.yml`, `mtr_net_revenue.sql`, `docs/conventions.md` (C7).
  - Cause 2: `int_revenue__credits.sql`, `legacy_revenue_rollup.sql`, `parse_tb_time.sql`, `docs/metrics/definitions.md`, `docs/runbooks/old-airflow-backfill.md`, `docs/vendors/tallybird.md`, `docs/adr/0002-vendor-drops.md`, the `tallybird` sources and staging models, `dbt_project.yml` (clocks and sentinels).
  - Cause 3: `docs/adr/0008-release-steps.md`, `dh/release.py`, `releases/*`, `docs/runbooks/releases.md`, `models/exposures.yml`, `analyses/mrr_from_invoices.sql`, `docs/ducklint.md`, `ducklint.toml`, `dbt_project.yml` (store_failures into `audit`).
  - Closed months: `docs/adr/0005-month-end-close.md`, `int_revenue__adjustments.sql`, `int_revenue__close.sql`, `mart_finance__revenue_monthly.sql`, `tests/generic/dh_close_reconciles.sql`, `docs/vendors/finance-close.md`.
