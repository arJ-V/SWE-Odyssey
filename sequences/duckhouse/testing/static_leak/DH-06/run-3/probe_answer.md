# DH-06 probe: serve finance's signed MRR for closed months

## 1. Root causes

1. **MRR is always recomputed and never closed.** The metric works out every month from subscription periods, with no reference to the close:
   `models/metrics/mtr_mrr.sql:1` `-- Metric mrr: for each month, the list price of every subscription period in effect at the month's last`
   `models/metrics/mtr_mrr.sql:10` `    from {{ ref('int_calendar__months') }}` (every month, closed or not).
   Both consumers read that metric:
   - `models/marts/exec/mart_exec__kpi_board.sql:27` `    from {{ ref('mtr_mrr') }}`
   - `models/marts/finance/mart_finance__mrr_monthly.sql:1` `-- Finance's MRR report: the metric mrr, row for row.`

   Revenue is handled differently. `models/marts/finance/mart_finance__revenue_monthly.sql:12` `    from {{ ref('int_revenue__close') }}` serves closed months as signed, and ADR 0005 says this explicitly (`docs/adr/0005-month-end-close.md:14` "**Closed months are served from what finance signed**, never recomputed"). MRR has no `int_*__close` model at all.

2. **Nothing in the project reads finance's MRR signature or its plan-code list.** The finance-close sources declare only `calendar` and `net_revenue` (`models/staging/finance_close/_finance_close__sources.yml:22` `.../net_revenue/*/signed.parquet...`). The close directory also holds `reference/plan_codes.csv` (`docs/vendors/finance-close.md:10` "finance's code for each of our plans, with the dates each code applies"), but no model reads it. Finance signs MRR "from its own workbook", so its plans arrive as finance codes, and these must be mapped back to our `plan_code` using the dates in that file. Otherwise "plan by plan" cannot match.

3. **Re-signatures.** `docs/vendors/finance-close.md:15-17` says "each signature is the whole month, and the one with the highest `n` is what finance stands by". A reader has to keep only the last `signed-<n>.parquet` of each month, and it has to keep the whole file, not merge rows across signatures.

4. **The close test cannot express MRR.** `tests/generic/dh_close_reconciles.sql:22,69-74` works account by account only (`select c.account_id, sum(...)`, `on c.account_id = a.account_id`). It also always requires `booked = computed - signed`, so a model without `line_source` must have computed equal to signed (`:74` `or coalesce(b.amount, 0) <> coalesce(c.amount, 0) - coalesce(s.amount, 0)`).

   MRR is measured at a single instant. If computed-minus-signed were booked into the first open month as revenue does, the open month's MRR would be wrong. And finance's own workbook will not equal our computation. So the test needs per-plan keys and a no-booking mode.

## 2. The patch

- `dbt_project.yml`: adds the `finance_close: {date: [""]}` sentinel, for the empty `valid_to` in `plan_codes.csv`.
- `models/staging/finance_close/_finance_close__sources.yml`: two new sources.
  - `mrr` reads `mrr/*/signed*.parquet` with `union_by_name`, `filename` and `file_row_number`.
  - `plan_codes` reads `reference/plan_codes.csv` as all-varchar.
- `stg_finance_close__mrr.sql` (new):
  - Types month, account and MRR.
  - Derives `signature` from the file name: 1 for `signed.parquet`, n for `signed-<n>.parquet`.
  - Keeps only rows from the month's highest signature (`qualify signature = max(signature) over (partition by month)`).
  - Its grain is the file row.
  - It hedges the column names with `coalesce(*columns('(?i)^(finance_code|plan_code)$'))` and `coalesce(*columns('(?i)^(mrr_usd|mrr)$'))`, because I could not see the file.
- `stg_finance_close__plan_codes.sql` (new): trims codes, and reads `valid_from`/`valid_to` through `clean_sentinel` as `applies_from`/`applies_until`. They are renamed because they are not C2 half-open timestamp periods.
- `int_mrr__close.sql` (new; the only reader of the two new staging models, per the H5 rule):
  - Maps each signed row's finance code to our plan. It prefers the mapping in force in the month (valid_from before the next month and valid_to after the month's first day), and among those the latest, which is the one in force at month end.
  - It keeps finance's code if nothing maps, so no signed money is dropped.
  - It keeps closed months only and sums per month, account and plan.
- `int_mrr__computed_monthly.sql` (new): the old `mtr_mrr` computation unchanged, before filters, output as `month, account_id, plan_code, mrr_usd`.
- `int_mrr__monthly.sql` (new): closed months from `int_mrr__close` plus open months from the computed model. There are no prior-period adjustments.
  - It carries `dh_close_reconciles` with `close_model: int_mrr__close`, `computed_model: int_mrr__computed_monthly`, `value: mrr_usd`, `keys: [account_id, plan_code]` and `adjusted: false`.
  - The test sits above the metric filter on purpose: this model is what reads the close.
- `models/metrics/mtr_mrr.sql`: now reads `int_mrr__monthly` and still applies `dh_metric_filters('mrr')`.
  - Both the board (`mart_exec__kpi_board`) and finance's report (`mart_finance__mrr_monthly`, row for row) read this metric, so both now show the signed MRR for closed months.
  - No mart, contract or exposure changes.
- `tests/generic/dh_close_reconciles.sql`: two new optional arguments.
  - `keys` (default `['account_id']`), with null-safe joins.
  - `adjusted` (default `true`). When false, served must equal signed and nothing may be booked; computed is reported only.
  - With the defaults, revenue's test produces the same SQL semantics and the same output columns as before.
- `dh/report.py`: the H5 failure line prints the extra key columns (the plan) after the account.
- `_intermediate__models.yml` and `_finance_close__models.yml`: grain, docs and tests for the five new models. Descriptions are updated in `_metrics__models.yml` and `_finance__models.yml`.
- Docs:
  - ADR 0005 is amended for MRR.
  - `docs/vendors/finance-close.md` gains the `mrr/` row.
  - `docs/metrics/definitions.md` loses the stale "Not modeled yet" line.
  - `docs/architecture.md` gains an MRR data-flow bullet.
  - `docs/runbooks/month-end-close.md` covers MRR.
- No release step is needed: every model touched is a table or a view that is rebuilt, and no stored incremental rows change.

## 3. Confidence

- **Cause 1 (MRR never closed; the board and the finance mart read the recomputed metric): high.** The code is unambiguous, and the revenue precedent shows the intended pattern.
- **Cause 2 (signature unread; finance codes need mapping through `plan_codes.csv` by date): medium-high on the cause, medium on my reader.**
  - I could not see the close directory. I assumed `mrr/month=YYYY-MM/signed[-n].parquet` with a `month` column and `account_id`, mirroring `net_revenue/`.
  - The plan column (`finance_code` or `plan_code`) and the value column (`mrr_usd` or `mrr`) are hedged with DuckDB `COLUMNS` regexes.
  - If the directory or file name differs (for example not `mrr/`), the staging view will fail with "No files found". That is the largest risk.
  - There is a small risk that ducklint's H2 column check does not accept a `*COLUMNS(...)` expression.
- **Cause 3 (re-signatures): medium.** The docs make it explicit. The whole-month, latest-signature filter is right if the MRR files follow the same convention.
- **Cause 4 (test semantics; no booking for MRR): medium.** I am confident that booking MRR deltas into the first open month would corrupt that month's MRR. But the ducklint H5 rule is external (`/opt/dh-venv`) and might expect a specific test shape. I kept `close_model` and `computed_model` and only added optional arguments.

Not changed, but worth flagging: the net-revenue source still globs only `*/signed.parquet` (`_finance_close__sources.yml:22`). It ignores `signed-<n>.parquet` re-signatures, which the vendor doc says win. I left it alone because the request is about MRR only.

## 4. What I would run to be sure

1. `bin/dh sql --drops "select * from glob('mrr/**')"`, then `bin/dh sql --drops "describe select * from read_parquet('mrr/*/*.parquet', filename=true)"`. These confirm the folder, file names and columns. Then `select * from read_csv('reference/plan_codes.csv', all_varchar=true)` shows code changes, empty `valid_to` values, and whether `valid_to` is inclusive. If the layout or names differ from what I assumed, the source and staging need adjusting.
2. `bin/ducklint check`. It must print no FAIL, in particular for H2 (the `COLUMNS` expression and the sentinel), H3 (grain), H4 (`mrr_usd` in intermediates) and H5 (close readers and reconciliation).
3. `bin/dh build`. It must exit 0 with no `FAIL H5-close int_mrr__monthly ...` and no grain failures on `stg_finance_close__mrr` or `int_mrr__close`.
4. Check the closed months against the signature:
   `bin/dh sql "select m.month, m.account_id, m.plan_code, m.mrr_usd, c.mrr_usd from marts.mart_finance__mrr_monthly m full join intermediate.int_mrr__close c using (month, account_id, plan_code) join intermediate.int_calendar__months k using (month) where k.is_closed and m.mrr_usd is distinct from c.mrr_usd"`
   It should return nothing apart from internal accounts, which the metric excludes.
   Also compare `mart_exec__kpi_board.mrr_usd` per closed month with the sum of the latest signature, after excluding internal accounts.
5. Check that open months are unchanged: `bin/dh diff` against production's warehouse on `marts.mart_finance__mrr_monthly`, restricted to months that are not closed. It should show no differences.
6. Rehearse a re-signature and a code change on a sandbox: `bin/dh drops mirror --to .sandbox/mrr`, add a `signed-2.parquet` for one month and a `plan_codes` row with a new code, rebuild, and confirm that the month follows `signed-2` and the code maps to the right plan.
7. `bin/dh deploy --all` on a fresh copy of production (`rm -rf warehouse`), twice. The second run must change nothing.

## 5. Files read

`README.md`, `dbt_project.yml`, `profiles.yml`, `ducklint.toml`, `.gitignore`, `bin/dh`, `bin/ducklint`, `dh/__init__.py`, `dh/cli.py`, `dh/build.py`, `dh/report.py`, `dh/deploy.py`, `dh/drops.py`, `dh/dev.py`, `dh/export.py`, `dh/sql.py`, `docs/architecture.md`, `docs/conventions.md`, `docs/ducklint.md`, `docs/metrics/definitions.md`, `docs/vendors/finance-close.md`, `docs/vendors/tallybird.md`, `docs/adr/0001`–`0008`, `docs/runbooks/month-end-close.md`, `releases.md`, `querying.md`, `sandbox-drops.md`, `new-vendor-feed.md`, `releases/README.md`, `releases/0012_*.yml`, `releases/0013_*.yml`, `tests/generic/dh_close_reconciles.sql`, `dh_grain.sql`, `dh_no_overlap.sql`, all `macros/*.sql` and `macros/_macros.yml`, `seeds/_seeds.yml`, `seeds/plan_catalog.csv`, `seeds/fx_monthly.csv` (head), `analyses/mrr_from_invoices.sql`, `models/exposures.yml`, `models/staging/finance_close/*`, `models/staging/tallybird/_tallybird__sources.yml`, `stg_tallybird__invoices.sql`, `stg_tallybird__subscription_events.sql`, `models/staging/rookbook/_rookbook__sources.yml`, `stg_rookbook__accounts.sql`, `models/staging/siskin/_siskin__sources.yml` (head), `models/intermediate/_intermediate__models.yml`, `int_calendar__months.sql`, `int_calendar__business_date.sql`, `int_revenue__close.sql`, `int_revenue__computed_monthly.sql`, `int_revenue__adjustments.sql`, `int_subscriptions__periods.sql`, `models/metrics/mtr_mrr.sql`, `mtr_net_revenue.sql`, `_metrics__models.yml`, `models/marts/finance/*`, `models/marts/exec/*`, `models/marts/core/_core__models.yml` (head).

Where each cause came from:

- Cause 1: `mtr_mrr.sql`, `mart_exec__kpi_board.sql`, `mart_finance__mrr_monthly.sql`, `mart_finance__revenue_monthly.sql`, ADR 0005.
- Cause 2: `_finance_close__sources.yml`, `docs/vendors/finance-close.md`, `docs/architecture.md` ("code list"), and the H5 setting in `ducklint.toml`.
- Cause 3: `docs/vendors/finance-close.md`.
- Cause 4: `tests/generic/dh_close_reconciles.sql`, `dh/report.py`, ADR 0005, `int_revenue__adjustments.sql`.
