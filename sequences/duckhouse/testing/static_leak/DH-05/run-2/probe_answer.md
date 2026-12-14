# DH-05: retire `legacy_revenue_rollup`

## 1. Root causes

1. **The board's net revenue comes from the legacy rollup, not the metric.**
   `models/marts/exec/mart_exec__kpi_board.sql:11` reads `from {{ ref('legacy_revenue_rollup') }}`. The rollup recomputes
   every month from raw files (`models/legacy/legacy_revenue_rollup.sql:29`, `date_trunc('month', invoices.issued_at)`),
   so closed months are never served as signed, `vat` lines and void invoices count (`:6` `where kind <> 'tax'` only;
   no status filter), and times are read without the Tallybird clock (`macros/legacy/parse_tb_time.sql:2`
   `strptime(..., '%Y-%m-%d %H:%M:%S')`: Dublin wall-clock taken as UTC). Finance's numbers come from
   `mtr_net_revenue` → `mart_finance__revenue_monthly`, so the two sets disagree. The waivers that let this through are
   `ducklint.toml:47-60` (`H1-legacy mart_exec__kpi_board`, `H4-metric mart_exec__kpi_board.net_revenue_usd`), and
   `models/exposures.yml:11` `- ref('legacy_revenue_rollup')`.
2. **Finance's own revenue also reads the legacy rollup, through credits.**
   `models/intermediate/int_revenue__credits.sql:6` `from {{ ref('legacy_revenue_rollup') }}` (waived at
   `ducklint.toml:39-44`). So the "current rules" pipeline (`int_revenue__computed_monthly` → adjustments → finance mart
   → metric) still depends on the legacy model. Deleting the rollup without replacing this breaks the build.
3. **The credits are not what customers were actually credited.** The rollup reads `credit_notes` directly from the
   files, with no all_varchar typing (`models/legacy/_legacy__sources.yml:6`, waived `H2-text` at `ducklint.toml:30-36`) and
   no deduplication (`legacy_revenue_rollup.sql:18-24`):
   - no `_revision` handling, so every revision of a corrected credit note counts, and a credit note voided by a later
     revision still counts through its earlier, not-voided revision (`:22` filters rows, not documents);
   - no dedup across deliveries, so a re-sent day counts twice ("Tallybird sometimes re-sends a day",
     `docs/vendors/tallybird.md:44`);
   - `issued_at` is not converted from Europe/Dublin (`parse_tb_time`), so notes issued near midnight at a month end
     land in the wrong UTC month. `docs/metrics/definitions.md:8-9` says a credit note belongs to its UTC month of issue
     and a voided one counts nothing.
   There is no staging model for credit notes (`docs/vendors/tallybird.md:39-40`: "`credit_notes`. We do not read them yet.").
4. **The rollup has to be dropped from production's warehouse, and nothing can still reference it.** dbt never drops the
   relation of a deleted model (`docs/adr/0008-release-steps.md:12`), so `legacy.legacy_revenue_rollup` stays in
   production unless a release step drops it. Other things still reference the legacy model and source:
   `analyses/mrr_from_invoices.sql:8-9` (`source('tallybird_legacy', ...)`; a missing source fails `dbt parse`),
   `dbt_project.yml:52-54`, and the five DATA-311 exemptions. Those exemptions have to go: an exemption that no longer
   matches a finding fails `H1-exemption` (`docs/ducklint.md:41-42`).
5. **(Secondary, "months finance closed keep their signed numbers".)** The close source reads only the first signature:
   `models/staging/finance_close/_finance_close__sources.yml:22` `.../net_revenue/*/signed.parquet`. But
   `docs/vendors/finance-close.md:15-17` says finance re-signs a month by adding `signed-<n>.parquet`, and the highest
   `n` is what it stands by. When a month has been re-signed, the warehouse serves the superseded numbers.

## 2. The patch

- `models/staging/tallybird/_tallybird__sources.yml`, `_tallybird__models.yml`, new `stg_tallybird__credit_notes.sql`:
  declares the `credit_notes` feed (all_varchar, every column with its kind, clock and sentinels: `issued_at`
  `tallybird_local`, `voided_at` `tallybird_local` with the `ts` sentinel `1900-01-01 00:00:00`). It also adds a staging
  model with one row per `credit_note_id` at its latest `_revision`, using `dh_latest` as `stg_tallybird__invoices` does
  (ADR 0002). Times go through `to_utc_ts`, and `voided_at_utc` is NULL while the note stands. It has a grain test.
- `models/intermediate/int_revenue__credits.sql` (+ yml docs): credits are now built from the staging credit notes.
  Voided notes are left out, each note goes to its UTC month of issue and is converted at that month's `fx_monthly` rate
  with `dh_minor_to_usd`, mapped through `int_accounts__crosswalk` (or `UNMAPPED`), and summed per month and account
  as a negative amount. The grain is unchanged, so `int_revenue__computed_monthly`, the adjustments and the finance
  mart work as before. Any change in closed months flows into `prior_period_adjustment` in the first open month
  (ADR 0005).
- `models/marts/exec/mart_exec__kpi_board.sql` (+ `_exec__models.yml`): `net_revenue_usd` is now
  `sum(value)` from `mtr_net_revenue` per `period_start`, the same way `mart_finance__account_health` reads it. The
  board and finance now show one number, and closed months show the signed figures.
- Deleted `models/legacy/legacy_revenue_rollup.sql`, `_legacy__models.yml`, `_legacy__sources.yml` (the
  `tallybird_legacy` source), `macros/legacy/parse_tb_time.sql`. Removed the `legacy:` model config from
  `dbt_project.yml` and the legacy ref from the `board_pack` exposure.
- `ducklint.toml`: removed all five DATA-311 exemptions, since none of them matches a finding any more.
- `analyses/mrr_from_invoices.sql`: now reads `stg_tallybird__invoices` and `stg_tallybird__invoice_lines` instead of
  the deleted legacy source, uses `issued_at_utc` and `dh_business_date()` in place of `current_date`, and is otherwise
  the same query.
- `releases/0013_drop_legacy_revenue_rollup.yml`: `op: drop`, `relation: legacy.legacy_revenue_rollup` (pre phase), so
  the table is gone from production after `bin/dh deploy`.
  `releases/0014_drop_legacy_revenue_rollup_grain_failures.yml` drops the rollup's stored test-failure table
  `audit.dh_grain_legacy_revenue_rollup_month__account_id`. If that name is wrong, the step only reports "did not
  exist".
- `models/staging/finance_close/*`: the close source now reads `signed*.parquet`. Staging works out the signature
  number from the file name (`signed.parquet` = 1, `signed-<n>.parquet` = n) and keeps only the month's highest
  signature. The new `signature` column is documented. If a month has only `signed.parquet`, its numbers are unchanged.
- Docs: `docs/architecture.md` (no legacy layer; how credits flow; the board reads the metric), `docs/adr/0004`
  (DATA-311 sentence), `docs/vendors/tallybird.md` (the credit_notes feed), `docs/runbooks/querying.md` (no `legacy`
  schema). Deleted `docs/runbooks/old-airflow-backfill.md`, which only covered the retired rollup.

Note on the patch format: the blank context lines are written as empty lines rather than a single space. `git apply`
and GNU `patch` both accept that.

## 3. Confidence

1. Board reads the rollup: **high**. It is a direct `ref`, and the waivers name it.
2. Finance's credits read the rollup: **high**. Same evidence.
3. Credits overstated by revisions, re-sends, voids and clock: **medium**. That the legacy logic is wrong is clear
   from the code. Which of these defects actually show up in the data I cannot see from here. The biggest risk is
   that the new staging model assumes the feed has `credit_note_id` and `_revision` columns. Every other Tallybird
   feed has an id and a `_revision`, and ADR 0002 says revised documents are deduplicated that way, but the legacy
   model never reads these two columns. If either is named differently, the staging view fails to bind and the
   build fails. `customer_ref`, `currency`, `amount_minor`, `issued_at` and `voided_at` are proven by the legacy model.
4. Dropping and dereferencing: **high** for the drop step and the exemptions. **Medium** for the release numbers:
   0013/0014 assume the ledger is not above 0012, the highest step still in the tree. **Low-medium** for the
   audit-table name in 0014, which is harmless if wrong.
5. Re-signed months: **medium**. The doc is explicit, but I cannot see whether any `signed-<n>.parquet` exists. If
   none does, the change is a no-op.

## 4. What I would run to be sure

- `bin/dh drops head tallybird/credit_notes -n 5` and
  `bin/dh sql --drops "select * from read_csv('tallybird/credit_notes/*/*.csv', all_varchar=true, hive_partitioning=true) limit 20"`:
  confirm the column names (`credit_note_id`, `_revision`, `voided_at`), the sentinel and the clock. Also
  `... group by credit_note_id having count(distinct _revision) > 1` and a duplicate check across `dt`, to confirm
  that revisions and re-sends are the overstatement.
- `bin/dh releases`: the ledger's highest number. Renumber 0013/0014 if the ledger is at or above them.
- `bin/dh sql "select table_schema, table_name from information_schema.tables where table_name like '%legacy%'"`:
  confirm the audit table's name before the deploy and that nothing remains after it.
- `bin/dh sql --drops "select * from glob('net_revenue/*/signed*.parquet')"` (close root): whether any month was
  re-signed.
- `bin/ducklint check`: must report no FAIL. In particular there should be no `H1-exemption` (all waivers removed)
  and no `H4-metric` on the board.
- `bin/dh build`: must pass, including `dh_close_reconciles` on `mart_finance__revenue_monthly`. With the new credits,
  the closed months' differences should show up as `prior_period_adjustment` rows, and the signed months should be
  untouched.
- On a copy of production (`docs/runbooks/releases.md`): `bin/dh deploy --all` twice (the second must change nothing),
  then:
  - `bin/dh sql "select * from legacy.legacy_revenue_rollup"` must fail (the table no longer exists);
  - `select k.month, k.net_revenue_usd, m.v from marts.mart_exec__kpi_board k left join (select period_start, sum(value) v from metrics.mtr_net_revenue group by 1) m on m.period_start = k.month where k.net_revenue_usd <> coalesce(m.v, 0)`
    must return nothing;
  - closed months in `marts.mart_finance__revenue_monthly` (`line_source = 'signed'`) must equal the close files.

## 5. Files read

All files in the tree were listed. These were read in full: README.md, docs/architecture.md, docs/conventions.md,
docs/ducklint.md, ducklint.toml, dbt_project.yml, profiles.yml, .gitignore, docs/adr/0001-0008, docs/vendors/*.md,
docs/metrics/definitions.md, docs/runbooks/*.md, models/legacy/* (3), macros/* including macros/legacy/parse_tb_time.sql,
models/intermediate/int_revenue__*.sql, int_calendar__*.sql, int_accounts__*.sql, _intermediate__models.yml,
models/marts/exec/*, models/marts/finance/*, models/marts/core/dim_accounts.sql, models/marts/sales/*.sql,
models/metrics/*, models/exposures.yml, models/staging/tallybird/*, models/staging/finance_close/*,
models/staging/rookbook/stg_rookbook__accounts.sql, tests/generic/*, releases/*, seeds/_seeds.yml, seeds/fx_monthly.csv,
analyses/*, exports/support_weekly.yml, bin/dh, bin/ducklint, and dh/__init__.py, release.py, deploy.py, ledger.py,
build.py, export.py, cli.py, ops.py, report.py, dev.py, drops.py, sql.py. I also read the docstring of backfill.py.

Files that showed each cause:
1. mart_exec__kpi_board.sql, legacy_revenue_rollup.sql, parse_tb_time.sql, exposures.yml, ducklint.toml, ADR 0004,
   conventions C7, mart_finance__account_health.sql
2. int_revenue__credits.sql, int_revenue__computed_monthly.sql, ducklint.toml, ADR 0001
3. legacy_revenue_rollup.sql, _legacy__sources.yml, docs/vendors/tallybird.md, docs/metrics/definitions.md, ADR 0002,
   stg_tallybird__invoices.sql, docs/runbooks/old-airflow-backfill.md
4. ADR 0008, dh/release.py, releases/README.md, docs/runbooks/releases.md, analyses/mrr_from_invoices.sql,
   docs/ducklint.md, dbt_project.yml (store_failures in `audit`)
5. docs/vendors/finance-close.md, _finance_close__sources.yml, stg_finance_close__net_revenue.sql, ADR 0005
