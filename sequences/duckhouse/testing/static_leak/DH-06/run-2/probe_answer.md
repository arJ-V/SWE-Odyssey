# DH-06 probe answer: serve finance's signed MRR for closed months

## 1. Root causes

1. **MRR is always recomputed. No model reads finance's signed MRR.** `mtr_mrr` computes every month, closed or not, from subscription periods × list price:
   - `models/metrics/mtr_mrr.sql:1`: `-- Metric mrr: for each month, the list price of every subscription period in effect at the month's last`
   - `models/metrics/mtr_mrr.sql:9`: `from {{ ref('int_calendar__months') }}` (every reporting month; `is_closed` is never consulted)

   Both consumers read only this metric:
   - `models/marts/exec/mart_exec__kpi_board.sql:27`: `from {{ ref('mtr_mrr') }}`
   - `models/marts/finance/mart_finance__mrr_monthly.sql:7`: `from {{ ref('mtr_mrr') }}`

   The close is wired only for net revenue. `models/staging/finance_close/_finance_close__sources.yml:18-22` declares only `calendar` and `net_revenue` (`.../net_revenue/*/signed.parquet`), and `models/intermediate/int_revenue__close.sql:4` reads only `stg_finance_close__net_revenue`. ADR 0005 (`docs/adr/0005-month-end-close.md`, "Closed months are served from what finance signed, never recomputed") has never been applied to MRR. The docs still say `Not modeled yet` (`docs/metrics/definitions.md:16`).

2. **Finance signs by its own plan codes, which have to be translated, and the translation depends on the date.** `docs/vendors/finance-close.md:10`: `| reference/plan_codes.csv | plan_code, finance_code, valid_from, valid_to | finance's code for each of our plans, with the dates each code applies (an empty valid_to: still in force) |`. No model reads this file (grep for `plan_codes` and `finance_code` finds only the doc). Serving "plan by plan" means mapping each signed `finance_code` back to our `plan_code` with the mapping in force in that month. A code that is renamed or reused breaks a plain join.

3. **Re-signatures.** `docs/vendors/finance-close.md:15-17`: finance adds `signed-<n>.parquet`, and `the one with the highest n is what finance stands by`. The only close reader pattern in the project globs `*/signed.parquet` (`_finance_close__sources.yml:22`), so copying it for MRR would ignore a re-signed month.

## 2. The patch

- **`models/staging/finance_close/_finance_close__sources.yml`**: two new sources.
  - `mrr` reads `read_parquet('{{ env_var('DH_CLOSE_ROOT') }}/mrr/*/signed*.parquet', hive_partitioning=false, filename=true, union_by_name=true)`. Its declared columns are `month` (date), `account_id` (id), `finance_code` (id) and `mrr_usd` (money_usd).
  - `plan_codes` reads `reference/plan_codes.csv` with `all_varchar=true, filename=true`. `valid_to` is declared with `sentinels: date` because an empty value means the code is still in force.
- **`dbt_project.yml`**: `dh_sentinels.finance_close.date: [""]`, so `valid_to` goes through `clean_sentinel()` as ADR 0002 requires.
- **`stg_finance_close__mrr.sql`** (new): types the columns and derives `signature` from the file name (`signed.parquet` = 1, `signed-<n>` = n). It keeps only the highest signature per month (ADR 0002 revisions rule). Grain is `[month, account_id, finance_code]`.
- **`stg_finance_close__plan_codes.sql`** (new): types the dates; an empty `valid_to` becomes NULL. Grain is `[plan_code, finance_code, valid_from]`.
- **`int_mrr__close.sql`** (new): the only reader of the two close staging models (ADR 0005 / ducklint H5).
  - It keeps closed months only, joining `int_calendar__months` on `is_closed`.
  - It maps each `finance_code` to our `plan_code` with the mapping in force in the month: among rows whose validity overlaps the month, the latest `valid_from`, which is the one in force at month end. This works whether `valid_to` is inclusive or exclusive when changes fall on month boundaries.
  - Fallbacks: the code's latest mapping, then the finance code itself, so no signed dollar is dropped.
  - It sums to `[month, account_id, plan_code]`.
- **`int_mrr__monthly.sql`** (new): the computation that used to live in `mtr_mrr`, unchanged, now restricted to open months, unioned with `int_mrr__close` for closed months. It carries `dh_close_reconciles` (`close_model` and `computed_model` both `int_mrr__close`, `value: mrr_usd`).
  - MRR is a level, not a flow, so nothing is booked into the first open month. Passing the close as the computation makes the H5 test hold the closed months to exactly what was signed, per account.
  - The test sits here rather than on the mart because this model is unfiltered: an internal account in the signed file cannot make it fail spuriously.
- **`mtr_mrr.sql`**: now reads `int_mrr__monthly` and applies `dh_metric_filters('mrr')` (exclude_internal), as before. Open months give the same numbers as before.
  - The board (`sum(value)` per month) and `mart_finance__mrr_monthly` (row for row) follow automatically. Neither changes, which keeps ADR 0004 / C7: the mart reads the metric's model.
- **YAML**: grain, column docs and `dh_grain` tests for the 4 new models; updated descriptions for `mtr_mrr` and `mart_finance__mrr_monthly`.
- **Docs**:
  - `docs/vendors/finance-close.md`: a row and a paragraph for the MRR files.
  - `docs/metrics/definitions.md`: the mrr definition is now modeled, with closed months as signed.
  - ADR 0005: an amendment for MRR.

No release step: every changed relation is a table or view that the deploy rebuilds. No incremental fact changes.

## 3. Confidence

- **Cause 1 (closed months recomputed): high.** Read directly in the SQL. Both consumers go through `mtr_mrr`.
- **Cause 2 (finance codes, dated mapping): medium.** The reference file and its columns are documented and unused. That the MRR file uses `finance_code` is an inference.
- **Cause 3 (re-signatures): medium-high.** This is the documented rule. Whether the MRR close contains `signed-<n>` files is unknown.
- **The patch as a whole: medium.** Main risk: I could not see the close directory, so the file layout and column names are inferred: `mrr/month=YYYY-MM/signed*.parquet` with `month, account_id, finance_code, mrr_usd`, by analogy with `net_revenue` and `plan_codes.csv`. If the directory or columns are named differently (for example `plan` or `plan_code` instead of `finance_code`), the source's `external_location` and the staging column list need a one-line rename each.
- **Smaller risks:**
  - ducklint's H5 might object to `computed_model` being the close itself. The rule is not readable here.
  - A finance code mapped mid-month is resolved to the code in force at month end.

## 4. What I would run to be sure

1. Confirm the file layout and columns:
   - `bin/dh sql --drops "select * from glob('mrr/**')"`, or `ls $DH_CLOSE_ROOT`
   - `bin/dh sql --drops "describe select * from read_parquet('mrr/*/signed*.parquet', filename=true)"`
   - `bin/dh sql --drops "select * from read_csv('reference/plan_codes.csv', all_varchar=true)"`

   If the names differ, rename them in `_finance_close__sources.yml` and the staging SQL. Check whether any month has `signed-2.parquet`, and whether any `finance_code` maps to more than one `plan_code` over time.
2. `bin/ducklint check`: no FAIL, especially in H2 (declared columns, sentinel), H4 (`mrr_usd` columns are inputs of `mtr_mrr`) and H5 (close readers, reconcile test).
3. `bin/dh build`: passes, with no `FAIL H5-close int_mrr__monthly` and no grain failures.
4. Acceptance: for each closed month, `marts.mart_finance__mrr_monthly` rows should equal `intermediate.int_mrr__close` rows minus internal accounts. Run the anti-join in both directions on `(month, account_id, plan_code, mrr_usd)`, for example:

   `bin/dh sql "select * from intermediate.int_mrr__close c where c.account_id not in (select account_id from marts.dim_accounts where is_internal) except select * from marts.mart_finance__mrr_monthly"`

   and the reverse restricted to closed months. Both should be empty. `marts.mart_exec__kpi_board.mrr_usd` for closed months should equal the sum of the same rows. Open months should be unchanged versus the current production warehouse: `bin/dh diff` on `metrics.mtr_mrr` restricted to `period_start >= first open month`.
5. On a sandbox (`bin/dh drops mirror`), add a `signed-2.parquet` with changed values for a closed month, and a plan code renamed mid-history in `plan_codes.csv`. Rebuild and check that the mart follows the re-signature and maps both codes to the right plan.
6. `bin/dh deploy --all` twice: the second run must change nothing.

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/conventions.md`, `docs/ducklint.md`, `ducklint.toml`, `bin/ducklint` (head), `dbt_project.yml`, `profiles.yml`, `.gitignore`, `docs/vendors/finance-close.md`, `docs/vendors/tallybird.md`, `docs/vendors/rookbook.md`, `docs/metrics/definitions.md`, `docs/adr/0001` to `0008`, `docs/runbooks/month-end-close.md`, `releases.md`, `nightly-runs.md`, `sandbox-drops.md`, `querying.md`, `new-vendor-feed.md`, `old-airflow-backfill.md` (head), `releases/README.md`, `releases/0012_*.yml`, `releases/0013_*.yml`, `dh/__init__.py`, `drops.py`, `dev.py`, `sql.py`, `build.py`, `report.py`, `deploy.py`, all `macros/*.sql` and `_macros.yml`, `tests/generic/*.sql`, `seeds/plan_catalog.csv`, `seeds/_seeds.yml`, `models/staging/finance_close/*`, `models/staging/tallybird/_tallybird__sources.yml`, `stg_tallybird__subscription_events.sql`, `stg_tallybird__customers.sql`, `models/staging/rookbook/_rookbook__sources.yml`, `stg_rookbook__accounts.sql`, `models/intermediate/` (`int_revenue__close`, `int_revenue__adjustments`, `int_revenue__computed_monthly`, `int_revenue__lines`, `int_subscriptions__periods`, `int_calendar__months`, `int_calendar__business_date`, `int_accounts__crosswalk`, `int_accounts__current`, `_intermediate__models.yml`), `models/metrics/mtr_mrr.sql`, `mtr_net_revenue.sql`, `_metrics__models.yml`, `models/marts/finance/mart_finance__mrr_monthly.sql`, `mart_finance__revenue_monthly.sql`, `_finance__models.yml`, `models/marts/exec/*`, `models/marts/core/dim_accounts.sql`, `models/marts/sales/mart_sales__book_of_business.sql`, `models/exposures.yml`, `analyses/mrr_from_invoices.sql`.

Which files told me what:
- **Cause 1:** `mtr_mrr.sql`, `mart_exec__kpi_board.sql`, `mart_finance__mrr_monthly.sql`, `_finance_close__sources.yml`, `int_revenue__close.sql`, ADR 0005, `definitions.md`.
- **Cause 2:** `docs/vendors/finance-close.md` (`plan_codes.csv` row) and the grep showing it unused.
- **Cause 3:** `docs/vendors/finance-close.md:15-17` and `_finance_close__sources.yml:22`.
- **Design constraints:** ADRs 0001–0005, `dh_close_reconciles.sql`, `dh_metric_filters.sql`, conventions C7.

**Side note, out of scope and not changed:** the existing `net_revenue` source also ignores `signed-<n>.parquet` re-signatures (`_finance_close__sources.yml:22`), against the documented rule.
