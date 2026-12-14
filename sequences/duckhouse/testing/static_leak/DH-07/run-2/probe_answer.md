# DH-07 probe answer: weekly active accounts after the CRM merges

## 1. Root causes

1. **The active-accounts metric gives each event to the account its Siskin organization number names, not to the account that organization belongs to today. Nothing in the metric path reads the CRM's merges.**
   - `models/marts/core/fct_product_events.sql:31`: `{{ dh_account_key('events.org_id', 'siskin') }} as account_id,`. The account comes straight from Siskin's `org_id` (`macros/dh_account_key.sql:7`: `coalesce('RB-' || lpad(cast(cast({{ column }} as bigint) as varchar), 6, '0'), 'UNMAPPED')`).
   - `models/metrics/mtr_active_accounts.sql:4`: `select * from {{ ref('fct_product_events') }}`, then `:12` `account_id,` and `:16` `group by 1, 2`. It groups on that raw key.
   - `models/marts/product/mart_product__weekly_active.sql:4`: `count(distinct account_id) as active_accounts,`. The dashboard counts those keys.
   - The CRM does record merges, but only the history uses them. See `models/staging/rookbook/stg_rookbook__accounts.sql:41` (`... as merged_into,`) and `models/marts/core/dim_accounts__history.sql:4-5` ("A merge shows on the losing account's last export; from its updated_at the account is `merged` for good"). Neither the fact, the metric nor the mart reads `merged_into`. `int_accounts__current.sql:20` (`where _drop_dt = (select max(_drop_dt) from snapshots)`) and therefore `dim_accounts` drop a merged-away account once it leaves the export.
   - Effect: since the merges (around 12 October), Siskin still sends the old organization numbers for part of each merged customer's users. Those events land on `RB-` keys the CRM no longer has, which are the "accounts nobody recognizes". The surviving account, which includes each of the three largest customers, keeps only the share sent under its own number, so its activity fell by about half. Past weeks were also attributed to the old number, so they do not count for today's account either.
   - Side effects of the same cause:
     - `exclude_internal` (`macros/dh_metric_filters.sql:21`, `account_id not in (select account_id from {{ accounts }} where is_internal)`) is tested against the stale key. An internal account that was merged away slips past the filter (conventions C7).
     - `qualifying_events` counts `count(distinct event_id)` (`mtr_active_accounts.sql:13`), but the fact's identity is `(org_id, event_id)` (`fct_product_events.sql:5`, `unique_key=['org_id', 'event_id']`; `_core__models.yml:77`). Once two organizations count for one account, colliding event ids would be undercounted.

2. **Possible, but I cannot confirm it without the drops: the staging of `merged_into` would garble a value already written as an account key.**
   - `models/staging/rookbook/stg_rookbook__accounts.sql:41`: `'RB-' || lpad({{ clean_sentinel('merged_into', 'rookbook', 'text') }}, 6, '0') as merged_into,`.
   - DuckDB's `lpad` truncates to 6 characters, so a value of `RB-000231` would become `RB-RB-000`. A plain record number such as `231` or `000231` is staged correctly.
   - I hardened this defensively. If the CRM's "record number" is not the account number at all (`_rookbook__sources.yml:44`, "the CRM's record number of the account it was merged into"), nothing in the declared columns can map it, and the fix in item 1 would map nothing. Section 4 has the check.

## 2. The patch

- **`models/intermediate/int_accounts__merges.sql`** (new, intermediate layer, reads staging only)
  - Lists every account the CRM merged away, with `current_account_id`, the account it belongs to today.
  - Takes each account's merge from its last export (`dh_latest` on `_drop_dt desc`). An account that came back after a merge is not listed.
  - Ignores a merge into an account the CRM never exported, and ignores self-merges.
  - Follows chains A→B→C with a bounded recursive CTE: 32 hops at most, and the deepest hop wins, which is unique per account.
  - Grain is `[account_id]`.
- **`models/intermediate/_intermediate__models.yml`**: registers the model with `meta.grain`, the `dh_grain` test (severity error, ADR 0003) and documented columns.
- **`models/metrics/mtr_active_accounts.sql`**
  - Left-joins the merge map and uses `coalesce(current_account_id, fact.account_id)` as `account_id`. Accounts never merged, and `UNMAPPED`, are unchanged (C1).
  - Then applies `is_qualifying` and `dh_metric_filters('active_accounts')` to the remapped account, so `exclude_internal` and `exclude_staff` still hold (C7, ADR 0004).
  - Groups by week and today's account. `qualifying_events` becomes `count(*)`: one fact row is one event by its grain `(org_id, event_id)`. This equals the old count for unmerged accounts and is correct for merged ones.
  - Output columns, grain and shape are unchanged.
  - The metric is a table rebuilt on every build, so every week in the fact is re-attributed, including weeks older than Siskin's 35-day landing that exist only in production. No stored rows change, so no release step is needed (ADR 0007/0008).
  - `mart_product__weekly_active` (the `product_weekly` dashboard) and `mart_finance__account_health.active_weeks` pick up the change through the metric, unchanged.
- **`models/metrics/_metrics__models.yml`**: updated the descriptions of `mtr_active_accounts` and its `account_id`.
- **`models/staging/rookbook/stg_rookbook__accounts.sql`**: strips a leading `RB-` before `lpad`, so a value already in key form is not double-prefixed or truncated. This changes nothing for plain record numbers.
- **`docs/metrics/definitions.md`, `docs/architecture.md`**: document the rule that activity counts for the account it belongs to today, and the new model.

`fct_product_events` is untouched. It keeps the account its organization's number names, as documented, so there is no `--full-refresh` and no rewrite of rows that only production holds.

## 3. Confidence

- **Cause 1 (activity not re-attributed after CRM merges): medium-high.**
  - The code path is certain. Fact, metric and mart key on the raw Siskin number, and nothing reads `merged_into`. The fix re-attributes every week.
  - The data story is inferred: merges around 12 October, with Siskin sending both old and new numbers. I could not look at the drops.
  - It explains both symptoms: unknown keys, and big customers at about half.
- **Cause 2 (`merged_into` staging): low.** It is a defensive hardening, harmless if the values are plain numbers. If the record number is a different identifier from the account number, the remap finds nothing to follow and this fix would be incomplete.
- **Gates.**
  - ducklint: medium-high. Layers are respected: an int model reads staging, and the metric reads int and core. The metric still applies `dh_metric_filters` and has the same outputs, and the new model has a grain declaration and test.
  - `dbt build`: the recursive CTE inside dbt-duckdb's `create table as (...)` should be accepted by DuckDB, but I have not run it.

## 4. What I would run to be sure

- `bin/dh sql --drops "select json->>'account_id', json->>'merged_into', dt from read_ndjson_objects('rookbook/accounts/*/*.jsonl', hive_partitioning=true) where json->>'merged_into' not in ('', 'N/A') order by dt"`
  - Confirms merges around 2026-10-12 and the format of `merged_into`.
  - Every staged `merged_into` should be an `account_id` the CRM exports. If not, cause 2 is real in a worse form: the record number is not the account number.
- `bin/dh sql "select account_id, count(*) from metrics.mtr_active_accounts where account_id not in (select account_id from marts.dim_accounts) and account_id <> 'UNMAPPED' group by 1"`
  - Before the patch: the "unrecognized" accounts, which should be the merged-away ones in `int_accounts__merges`.
  - After the patch: empty, except accounts deleted without a merge.
- Per-week `qualifying_events` for the three largest accounts, before and after.
  - After the patch: the survivor's total equals the sum over the survivor and its merged-away organizations in every week, with no step down at 12 October.
  - `sum(qualifying_events)` per week in the mart equals the fact's qualifying, non-staff, non-internal row count.
- Chain and internal cases, rehearsed on a mirror of the drops (`bin/dh drops mirror`):
  - an A→B then B→C merge counts A's events for C;
  - a merge into an internal account removes the activity.
- `bin/ducklint check`, `bin/dh build` (`--select +mtr_active_accounts+` while iterating, then in full). Then on a copy of production: `bin/dh deploy --all` twice; the second deploy must change nothing. Then `bin/dh nightly` and a diff of `metrics.mtr_active_accounts`.

## 5. Files read

- **Docs:** `README.md`, `docs/architecture.md`, `docs/conventions.md`, `docs/metrics/definitions.md`, `docs/adr/0001` to `0008`, `docs/ducklint.md`, `ducklint.toml`, `docs/runbooks/*.md` (all), `docs/vendors/siskin.md`, `docs/vendors/rookbook.md`.
- **Releases:** `releases/0012_rederive_product_events.yml`, `releases/0013_drop_legacy_revenue_rollup.yml`, `releases/README.md`.
- **Models:** `models/marts/product/mart_product__weekly_active.sql`, `models/metrics/mtr_active_accounts.sql`, `mtr_net_revenue.sql`, `mtr_tickets_opened.sql`, `mtr_first_response_hours.sql`, `mtr_mrr.sql`, `models/metrics/_metrics__models.yml`, `models/marts/core/fct_product_events.sql`, `dim_accounts.sql`, `dim_accounts__history.sql`, `_core__models.yml`, `models/staging/siskin/*`, `models/staging/rookbook/*`, `models/intermediate/int_accounts__crosswalk.sql`, `int_accounts__current.sql`, `_intermediate__models.yml`, `models/marts/finance/mart_finance__account_health.sql`, `models/marts/sales/mart_sales__book_of_business.sql`, `models/marts/product/_product__models.yml`, `models/exposures.yml`.
- **Macros, seeds, tests:** `macros/*.sql`, `macros/_macros.yml`, `dbt_project.yml`, `seeds/_seeds.yml`, `seeds/siskin_event_catalog.csv`, `tests/generic/dh_grain.sql`.
- **Tooling:** `bin/ducklint` (head), `dh/__init__.py`, `dh/build.py`, `dh/deploy.py`, `dh/release.py`, `dh/backfill.py`, `dh/report.py`.
- **Which files told me what:**
  - Cause 1: `fct_product_events.sql`, `macros/dh_account_key.sql`, `mtr_active_accounts.sql`, `mart_product__weekly_active.sql`, `stg_rookbook__accounts.sql`, `dim_accounts__history.sql`, `int_accounts__current.sql`, `macros/dh_metric_filters.sql`, `docs/vendors/siskin.md`. ADR 0007 and the nightly-runs runbook told me why the fix belongs in the metric and not in stored fact rows.
  - Cause 2: `stg_rookbook__accounts.sql`, `_rookbook__sources.yml`, `_rookbook__models.yml`.
