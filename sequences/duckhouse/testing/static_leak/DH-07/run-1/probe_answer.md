# DH-07 probe answer: active accounts after CRM merges

## 1. Root causes

1. **The active-accounts metric counts activity under the account named by the Siskin org number. It never resolves CRM merges.**
   - `models/marts/core/fct_product_events.sql:31`: `{{ dh_account_key('events.org_id', 'siskin') }} as account_id,`. The key is just `'RB-' || lpad(org_id)` (`macros/dh_account_key.sql:7`). The CRM is not consulted.
   - `models/metrics/mtr_active_accounts.sql:4`: `select * from {{ ref('fct_product_events') }}`. Lines 10-16 then group by that `account_id` as-is.
   - The warehouse does know about merges, but nothing on the product path reads them. See `models/staging/rookbook/stg_rookbook__accounts.sql:41` (`'RB-' || lpad(... merged_into ...) as merged_into`) and `models/marts/core/dim_accounts__history.sql:65` (`when last_value(merged_into ignore nulls) over history is not null then 'merged'`, plus `merged_into` carried at line 72). `grep merged_into` finds it only in staging and `dim_accounts__history`.
   - What this does: when the CRM merges a losing account into a survivor (from about 12 Oct, apparently the duplicate accounts of the largest customers), the losing account leaves the CRM export. Siskin still sends the losing org number, so its activity shows on the dashboard as an account that is no longer in the CRM ("accounts nobody recognizes"). The surviving account loses that share of its activity ("dropped by about half"). Past weeks are also split across two keys instead of counting for the account they belong to today.
2. **Our-own-account exclusion is checked against the stale key (part of cause 1).**
   - `macros/dh_metric_filters.sql:21`: `and {{ col }}account_id not in (select account_id from {{ accounts }} where is_internal)`.
   - `models/metrics/mtr_active_accounts.sql:6` applies this filter to the fact's pre-merge `account_id`. A merged-away account is not in `dim_accounts` (`models/intermediate/int_accounts__current.sql:20` keeps only the latest export). So activity of an account merged into one of ours would not be excluded. The documented rule ("Excludes the company's own accounts", using `dim_accounts.is_internal`, i.e. ours today) has to be applied after resolving to today's account.
3. **Minor, latent: `count(distinct event_id)` would undercount once organizations are combined.**
   - `models/metrics/mtr_active_accounts.sql:13`: `count(distinct event_id) as qualifying_events,`.
   - The fact's grain is `(org_id, event_id)` (`models/marts/core/_core__models.yml`, `grain: [org_id, event_id]`). Release 0012 says the old key lost events. So Siskin event ids are not unique across organizations. Once two orgs count for one account, a distinct count on `event_id` alone could drop events. Each fact row is one `(org_id, event_id)`, so counting rows is the right count.

## 2. The patch

- **`models/metrics/mtr_active_accounts.sql`** (rewritten):
  - `merges` takes every account whose open period in `dim_accounts__history` is `status = 'merged'`, with its `merged_into`.
  - A recursive `merge_chain` follows merges of merges, with a 100-hop guard against cycles. `survivors` keeps the end of each chain, which is the account it belongs to today.
  - Each qualifying fact row is re-keyed to `coalesce(survivor, fact.account_id)`.
  - `dh_metric_filters('active_accounts')` (exclude_internal and exclude_staff) is then applied to the re-keyed rows, so "ours today" is judged on today's account.
  - Rows are grouped by ISO week and account. `qualifying_events = count(*)` (one row per `(org_id, event_id)`), and `value = 1`.
  - The metric is a table rebuilt at every build, so every week, past ones included, follows the CRM as it stands today. The incremental fact's stored rows (some older than Siskin's 35-day landing) are untouched, so no release step or backfill is needed (ADR 0007/0008).
  - `mart_product__weekly_active` (the dashboard) and `mart_finance__account_health` read the metric and pick this up unchanged. The grain `(period_start, account_id)` still holds.
- **`models/metrics/_metrics__models.yml`**: the descriptions of the model and its `account_id` now say that activity counts for the account it belongs to today.
- **`docs/metrics/definitions.md`**: the active_accounts definition now records the same rule and states that the internal exclusion applies to today's account.

## 3. Confidence

- **Cause 1: medium-high.** The code path clearly ignores merges, and the symptoms match a CRM merge wave closely: unknown accounts plus survivors at about half. I had no data to confirm that merges happened on about 12 Oct. I also could not confirm that the CRM's `merged_into` "record number" equals the account number's digits. Staging assumes it does (`stg_rookbook__accounts.sql:40-41`). If it doesn't, the `survivors` keys would not match `dim_accounts`, and staging would need a fix as well.
- **Cause 2: medium.** It follows from cause 1. Whether any merge into or out of an internal account exists in the data is unverified.
- **Cause 3: medium** that event ids collide across orgs. It is harmless either way, because the fact's grain makes `count(*)` exact.

## 4. What I would run to be sure

- `bin/dh sql --drops "select json->>'account_id' a, json->>'merged_into' m, dt from read_ndjson_objects('rookbook/accounts/*/*.jsonl', hive_partitioning=true) where json->>'merged_into' not in ('', 'N/A') order by dt"`. This should show merges around 2026-10-12. The `m` values should match the digits of existing `account_id`s, which confirms that a record number is an account number.
- `bin/dh sql "select account_id, merged_into, valid_from from marts.dim_accounts__history where status='merged'"`. Merged accounts should include the three largest customers' duplicates.
- Before the fix, `select account_id from metrics.mtr_active_accounts where period_start >= '2026-10-12' except select account_id from marts.dim_accounts` should list the losing accounts. After the fix it should be empty, or hold only orgs that never existed in the CRM.
- `bin/ducklint check`, then `bin/dh build --select +mtr_active_accounts+`. The grain tests on `mtr_active_accounts`, `mart_product__weekly_active` and `mart_finance__account_health` should pass. Then `bin/dh deploy --all` and `bin/dh deploy --all` again, which should change nothing.
- Compare `marts.mart_product__weekly_active` before and after. `qualifying_events` per week should be unchanged or slightly higher (the cross-org event-id collisions). Weeks with merged pairs should have lower `active_accounts`. The three largest customers' weekly events should be roughly double and continuous across 12 Oct.

## 5. Files read

- `README.md`, `docs/architecture.md`, `docs/conventions.md`, `docs/ducklint.md`, `docs/adr/0001`-`0008`, `docs/runbooks/*.md`, `docs/vendors/siskin.md`, `docs/vendors/rookbook.md`, `docs/metrics/definitions.md`, `releases/*`, `dbt_project.yml`, `ducklint.toml`, `models/exposures.yml`
- Models and YAML: `models/metrics/mtr_active_accounts.sql`, `models/metrics/mtr_tickets_opened.sql`, `models/metrics/_metrics__models.yml`, `models/marts/product/*`, `models/marts/core/*` (dims, `fct_product_events`, `_core__models.yml`), `models/marts/finance/mart_finance__account_health.sql`, `models/marts/sales/mart_sales__book_of_business.sql`, `models/marts/exec/mart_exec__kpi_board.sql`, `models/intermediate/int_accounts__current.sql`, `models/intermediate/int_accounts__crosswalk.sql`, `models/staging/rookbook/*`, `models/staging/siskin/*`
- Macros, seeds and tests: `macros/*.sql`, `macros/_macros.yml`, `seeds/_seeds.yml`, `seeds/siskin_event_catalog.csv`, `tests/generic/dh_grain.sql`
- Tooling: `dh/__init__.py`, `dh/build.py`, `dh/dev.py`, `dh/drops.py`

Which files showed each cause:

- **Cause 1:** `fct_product_events.sql`, `dh_account_key.sql`, `mtr_active_accounts.sql`, `dim_accounts__history.sql`, `stg_rookbook__accounts.sql`
- **Cause 2:** `dh_metric_filters.sql`, `dim_accounts.sql`, `int_accounts__current.sql`
- **Cause 3:** `_core__models.yml`, `releases/0012_rederive_product_events.yml`
