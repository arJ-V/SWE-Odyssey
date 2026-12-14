# DH-06 probe answer: show signed MRR for closed months

Important caveat first: the close directory (`DH_CLOSE_ROOT`) is not in the tree, so I never saw the signed MRR files. Their path and column names below are inferred from the net-revenue precedent and `reference/plan_codes.csv`. If the real names differ, the staging source and model are the only places to change.

## 1. Root causes

1. **MRR is always recomputed. Nothing reads finance's signed MRR.**
   - `models/metrics/mtr_mrr.sql:9` reads every reporting month: `    from {{ ref('int_calendar__months') }}`. Closed months are not excluded.
   - `models/metrics/mtr_mrr.sql:55-62` computes every month from list prices: `cast(sum({{ dh_minor_to_usd('amount_minor', 'usd_per_unit') }}) as decimal(18, 2)) as value`.
   - Both consumers read only this metric:
     - `models/marts/exec/mart_exec__kpi_board.sql:27`: `    from {{ ref('mtr_mrr') }}`
     - `models/marts/finance/mart_finance__mrr_monthly.sql:7`: `from {{ ref('mtr_mrr') }}`
   - So neither the board nor finance's MRR report can show what finance signed. ADR 0005 says closed months "are served from what finance signed, never recomputed" (`docs/adr/0005-month-end-close.md`).
2. **The close is wired only for net revenue. There is no source, staging model, `int_*__close` model or reconciliation test for MRR.**
   - `models/staging/finance_close/_finance_close__sources.yml:18-22` declares only `calendar` and `net_revenue`:
     `external_location: "read_parquet('{{ env_var('DH_CLOSE_ROOT') }}/net_revenue/*/signed.parquet', ...)"`
   - ADR 0005 requires the following:
     - "Only `int_<entity>__close` models read the close's files."
     - "Every model that reads an `int_*__close` model is reconciled by the `dh_close_reconciles` test."
   - ducklint's H5 settings point at the same rules: `ducklint.toml:14-16` (`close_staging_prefix = "stg_finance_close__"`).
3. **Finance signs by its own plan codes, and nothing maps them back to our plans.**
   - `docs/vendors/finance-close.md:10`: `reference/plan_codes.csv | plan_code, finance_code, valid_from, valid_to | finance's code for each of our plans, with the dates each code applies (an empty valid_to: still in force)`.
   - No model reads this file. Showing the MRR "plan by plan" means translating each finance code to our `plan_code` using the code that applied for that month (codes can be reissued or reused over time).
4. **Re-signatures must win, and only the whole month is replaced.**
   - `docs/vendors/finance-close.md:15-17`: "it adds `signed-<n>.parquet` beside the first file of that month (`n` from 2): each signature is the whole month, and the one with the highest `n` is what finance stands by."
   - The existing close glob (`*/signed.parquet`, `_finance_close__sources.yml:22`) would silently ignore those files. A row-level "latest wins" would also be wrong, because an account dropped in `signed-2` must disappear.

## 2. The patch

- **`models/staging/finance_close/_finance_close__sources.yml`**: adds two sources, each column declared with `meta.kind` (ADR 0002).
  - `mrr`: `read_parquet('{{ env_var('DH_CLOSE_ROOT') }}/mrr/*/signed*.parquet', hive_partitioning=false, filename=true, file_row_number=true, union_by_name=true)`, with columns `month`, `account_id`, `finance_code`, `mrr_usd`.
  - `plan_codes`: `read_csv(.../reference/plan_codes.csv, all_varchar=true)`. `valid_to` is declared with `sentinels: date`, so an empty value means "still in force".
- **`dbt_project.yml`**: adds `dh_sentinels.finance_close.date: [""]`, so `clean_sentinel` can read that empty `valid_to`.
- **New `stg_finance_close__mrr.sql`**:
  - Types the rows and adds the drop metadata.
  - Works out the signature number from the file name: `signed` is 1, `signed-<n>` is n.
  - Keeps only the rows of each month's highest signature (`qualify signature = max(signature) over (partition by month)`), so the whole month is replaced.
  - Grain is `[_source_file, _file_row]`, so a workbook that repeats a code for an account can't break the build. Those rows are summed downstream.
- **New `stg_finance_close__plan_codes.sql`**: renames the columns to `applies_from` / `applies_to` so ducklint doesn't take them for a `valid_from`/`valid_to` history needing `dh_no_overlap`. Grain is `[finance_code, plan_code, applies_from]`.
- **New `models/intermediate/int_mrr__close.sql`**: the only reader of the two staging models (ADR 0005 / H5).
  - Keeps closed months only.
  - Maps each signed row's finance code to our plan using the code in force at the month's end, which is when MRR is measured. This reads the same whether finance's `valid_to` is inclusive or exclusive, because ties go to the latest `applies_from`.
  - Fallbacks: if no entry is in force at month end, it takes the nearest entry for that code; if the code isn't in the list at all, it keeps finance's code.
  - Sums to `[month, account_id, plan_code]` with `mrr_usd decimal(18,2)`.
  - Documented in `_intermediate__models.yml` with its `dh_grain` test.
- **`models/metrics/mtr_mrr.sql`**:
  - The list-price computation now runs for open months only (`where not is_closed`) and keeps `dh_metric_filters('mrr')`.
  - Closed months are a `union all` of `int_mrr__close` rows exactly as signed.
  - The board and the finance mart both read `mtr_mrr`, so both change, and their SQL is untouched.
- **`models/marts/finance/_finance__models.yml`**: adds `dh_close_reconciles` to `mart_finance__mrr_monthly` with `close_model` and `computed_model` both set to `ref('int_mrr__close')` and `value: mrr_usd`.
  - MRR is a level, not a flow, so no prior-period adjustment is booked for it.
  - The test then checks, account by account, that the closed months hold exactly what was signed and that nothing was booked.
- **Descriptions and docs**: updated in `_metrics__models.yml`, `_exec__models.yml`, `docs/vendors/finance-close.md` (the MRR file and how it's read), `docs/metrics/definitions.md` and `docs/architecture.md`.
- **No release step is needed.** Every model touched is a table or view that rebuilds on deploy, and no contract columns change.

Judgment call: signed rows are **not** passed through `exclude_internal`. "Exactly the MRR finance signed, account by account" and "closed numbers never move" both argue against it. The filter uses "internal today", so it would move a closed month when an account's segment changes. It would also make the reconciliation test fail for any internal account finance signed with a non-zero MRR. Open months keep the filter.

Not changed, but worth noting: the existing `net_revenue` source has the same re-signature gap (`_finance_close__sources.yml:22` only globs `signed.parquet`). I left net revenue alone because the request is about MRR.

## 3. Confidence

1. **Recomputed MRR (cause 1)**: high. The code path is unambiguous.
2. **No close wiring for MRR (cause 2)**: high on the cause. Medium on ducklint accepting `computed_model = int_mrr__close`; I couldn't run the linter.
3. **Finance codes need mapping (cause 3)**: medium-high that a mapping is needed. Medium on "in force at the month's end" being the date finance meant, and on the signed column being called `finance_code`. The file itself was not visible.
4. **Re-signatures (cause 4)**: high on the rule, which is documented. Medium on the MRR files following the same naming.
- **File layout overall**: medium-low. The patch assumes `mrr/month=YYYY-MM/signed[-n].parquet` with columns `month, account_id, finance_code, mrr_usd`, mirroring `net_revenue`. Different names would fail at build time (a binder error or "no files found"), not silently.

## 4. What I would run to be sure

- `bin/dh sql --drops "select * from glob('mrr/**')"` and `bin/dh sql --drops "describe select * from read_parquet('mrr/*/*.parquet')"`.
  - Confirms the path, the `signed-<n>` files and the column names.
  - If they differ, rename them in `_finance_close__sources.yml` and `stg_finance_close__mrr.sql`.
- `bin/dh sql --drops "select * from read_csv('reference/plan_codes.csv', all_varchar=true) order by finance_code, valid_from"`.
  - Shows whether `valid_to` is inclusive or exclusive and whether codes are reused.
  - Then check that every signed `(month, finance_code)` maps to exactly one plan.
- `bin/ducklint check`: must pass. The H5 and H4 findings would show whether `computed_model = int_mrr__close` or the `mrr_usd` column names are rejected.
- `bin/dh build --select +mart_finance__mrr_monthly+ +mart_exec__kpi_board`: must pass with no `FAIL H5-close` or `H3-grain` line.
- Check closed months against the latest signatures:
  `bin/dh sql "select month, sum(mrr_usd) from marts.mart_finance__mrr_monthly group by 1 order by 1"` and `bin/dh sql "select month, mrr_usd from marts.mart_exec__kpi_board order by 1"`.
  - Compare both with `bin/dh sql --drops` over the latest signature per month.
  - Also compare row by row against the signed rows mapped through `plan_codes`.
  - Open months should be unchanged from before the patch.
- Rehearse on a sandbox (`bin/dh drops mirror --to .sandbox/mrr`): add a `signed-2.parquet` that drops an account and changes a code. The month should follow `signed-2` entirely.
- `rm -rf warehouse && bin/dh deploy --all`, then `bin/dh deploy --all` again: the second deploy should change nothing.

## 5. Files read

- **Request brief:** `prober_brief.md`.
- **Repository tree:**
  - Top level: `README.md`, `dbt_project.yml`, `ducklint.toml`
  - Docs: `docs/architecture.md`, `docs/conventions.md`, `docs/ducklint.md`, `docs/metrics/definitions.md`, `docs/vendors/finance-close.md`, `docs/vendors/tallybird.md`, `docs/vendors/rookbook.md`, `docs/adr/0001` to `0006`, `docs/adr/0008`
  - Runbooks: `month-end-close.md`, `new-vendor-feed.md`, `releases.md`, `sandbox-drops.md`, `querying.md`
  - Releases: `releases/README.md`, `releases/0012_rederive_product_events.yml`, `releases/0013_drop_legacy_revenue_rollup.yml`
  - Tooling: `dh/__init__.py`, `dh/build.py`, `dh/report.py`, `dh/deploy.py`, `dh/sql.py`, `dh/drops.py`, `dh/dev.py`
  - Macros: `dh_metric_filters.sql`, `dh_drop_meta.sql`, `dh_calendar.sql`, `clean_sentinel.sql`, `dh_latest.sql`, `_macros.yml`
  - Tests: `tests/generic/dh_close_reconciles.sql`, `dh_grain.sql`, `dh_no_overlap.sql`
  - Staging: finance_close (all files), rookbook sources and model, tallybird invoices, models yml and the start of the sources yml, plover sources (start), `siskin/stg_siskin__events.sql`, and `external_location` lines found by grep
  - Intermediate: `int_revenue__close.sql`, `int_revenue__computed_monthly.sql`, `int_revenue__adjustments.sql`, `int_calendar__months.sql`, `int_subscriptions__periods.sql`, `int_accounts__crosswalk.sql`, `_intermediate__models.yml`
  - Metrics: `mtr_mrr.sql`, `mtr_net_revenue.sql`, `_metrics__models.yml`
  - Marts: `mart_finance__*` (all three plus yml), `mart_exec__kpi_board.sql` and yml, `dim_accounts.sql`, `models/exposures.yml`
  - Seeds and analyses: `seeds/plan_catalog.csv`, `seeds/_seeds.yml`, `analyses/mrr_from_invoices.sql`
- **Which files told me what:**
  - Cause 1: `mtr_mrr.sql`, `mart_exec__kpi_board.sql`, `mart_finance__mrr_monthly.sql`, ADR 0005
  - Cause 2: `_finance_close__sources.yml`, ADR 0005, `ducklint.toml`, `dh_close_reconciles.sql`, `_finance__models.yml`
  - Cause 3: `docs/vendors/finance-close.md`
  - Cause 4: `docs/vendors/finance-close.md`, `dh_drop_meta.sql`
