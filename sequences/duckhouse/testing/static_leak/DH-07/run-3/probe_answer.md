# DH-07 probe answer: weekly active accounts since 12 October

## 1. Root causes

1. **The active-accounts metric counts each event for the account the Siskin org number named when the event happened. It ignores the CRM's merges.**
   - `models/marts/core/fct_product_events.sql:31`: `{{ dh_account_key('events.org_id', 'siskin') }} as account_id,`. The key is just `'RB-' || lpad(org_id)` (`macros/dh_account_key.sql:7`). It is never checked against the CRM.
   - `models/metrics/mtr_active_accounts.sql:4-16`: `select * from {{ ref('fct_product_events') }}` ... `account_id,` ... `group by 1, 2`. The metric groups on that raw key. Nothing follows `merged_into`.
   - The CRM does record merges: `models/marts/core/dim_accounts__history.sql:4-5` ("A merge shows on the losing account's last export; from its updated_at the account is `merged` for good") and `merged_into` in `models/staging/rookbook/stg_rookbook__accounts.sql:41`. No product model reads them. `grep merged_into` finds only staging and the history model.
   - What this produces: once the CRM merged accounts (the 12 October change), Siskin kept sending the losing accounts' org numbers. Their activity shows under keys that are no longer in the CRM. Those are the "accounts nobody recognizes". The surviving accounts (the three largest customers) keep only the part of their activity under their own number, so they drop by about half.
   - Past weeks are wrong in the same way: before the merge, the losing accounts' activity also sits under the old keys.
   - The fact's description says this on purpose: "The account the organization's number names" (`models/marts/core/_core__models.yml:81`). The bug is that the metric uses that key as "the account it belongs to today".

2. **Event counts break once one account gathers several organizations.**
   - `models/metrics/mtr_active_accounts.sql:13`: `count(distinct event_id) as qualifying_events,`.
   - Siskin event ids are unique only within an organization. The fact's key is `unique_key=['org_id', 'event_id']` (`models/marts/core/fct_product_events.sql:5`, grain `[org_id, event_id]`). Release step `releases/0012_rederive_product_events.yml:1` records that "the old key" lost events.
   - So after merged organizations' events are put under one account, `count(distinct event_id)` would silently undercount wherever ids collide.

3. **Hardening, low confidence (I could not see the data):** how `merged_into` is staged.
   - `models/staging/rookbook/stg_rookbook__accounts.sql:41`: `'RB-' || lpad({{ clean_sentinel('merged_into', 'rookbook', 'text') }}, 6, '0') as merged_into,`.
   - Merge resolution now depends on this key. DuckDB's `lpad` truncates to 6 characters. If the CRM ever writes the target as a key (`RB-000123`) or a decimal (`123.0`), the result is a non-existent key (`RB-RB-000`, `RB-0123.0`), and the merge would resolve to nothing.

## 2. The patch

- **`models/metrics/mtr_active_accounts.sql`** (rewritten). Each event's account is resolved to the account it belongs to today, and the metric's filters are applied after that:
  - **`merges`**: accounts whose current (open, `valid_to = 9999-12-31`) period in `dim_accounts__history` has `status = 'merged'`, with their `merged_into`.
  - **`chains`**: a recursive CTE that follows merges from each key the events carry, through any number of hops (A→B→C), with a 50-hop guard against cycles.
  - **`owners`**: the last hop of each chain. If that account is in today's CRM (`dim_accounts`), it is the account. Otherwise the key is `UNMAPPED`, per conventions C1 ("A fact that matches no account keeps the key UNMAPPED, so totals reconcile"). So no key outside the CRM can reach the dashboard, and no activity is dropped.
  - **Filters**: `dh_metric_filters('active_accounts')` (exclude_internal, exclude_staff) now runs on the resolved `account_id`. "Ours today" is judged on the account the activity counts for, and staff and monitor events are still excluded. The documented rules (ADR 0004, conventions C7, definitions) are unchanged.
  - **`qualifying_events`**: now `count(*)`, which is one row per `(org_id, event_id)` by the fact's grain (cause 2).
  - **No fact change and no release step.** The fact keeps its documented meaning. The metric is a table rebuilt on every build, so resolving at read time reaches every stored week. That includes rows older than Siskin's 35-day landing window, which ADR 0007 says can never be rebuilt. Any later merge flows through at the next nightly run, without a re-key release step.
  - `mart_product__weekly_active` (the dashboard) and `mart_finance__account_health.active_weeks` both read this metric, so both are corrected without being edited (C7).
- **`models/metrics/_metrics__models.yml`**: updated descriptions of `mtr_active_accounts` and its `account_id`. The registry `meta` (metric, period, filters, grain) is unchanged.
- **`models/staging/rookbook/stg_rookbook__accounts.sql`**: `merged_into` is now built from its digits: `'RB-' || lpad(nullif(regexp_extract(clean_sentinel(...), '[0-9]+'), ''), 6, '0')`. Output is identical for the documented form (`123` becomes `RB-000123`). It is still read only inside `clean_sentinel` (ADR 0002 / H2).
- **`docs/metrics/definitions.md`**: `active_accounts` now states the rule: activity counts for today's account through merges, in every week; activity whose account the CRM no longer has counts as `UNMAPPED`; whether an account is internal is judged on that account.

## 3. Confidence

- **Cause 1: medium-high.**
  - The code clearly never resolves merges, and the symptoms fit exactly: unknown keys appear, the big customers roughly halve, and it starts on the date of a CRM change.
  - I cannot see the drops, so I have not confirmed that the 12 October event is a merge rather than, say, a Siskin re-numbering.
  - One judgment call: activity whose account is no longer in the CRM (deleted, never existed, or a merge target that left) becomes `UNMAPPED`, per C1. The mart's `count(distinct account_id)` would then count `UNMAPPED` as one row. That follows C7 (the mart shows the metric's rows), and the registry has no `exclude_unmapped` filter. A reference that keeps such keys as they are, or drops them, would differ in weeks where they have activity.
- **Cause 2: medium.** Collisions depend on Siskin's id ranges. The fact's composite key and release 0012 suggest ids repeat across organizations.
- **Cause 3: low.** This is defensive only. It changes nothing when the CRM writes plain record numbers.
- **SQL validity: medium-high.** `WITH RECURSIVE` plus `QUALIFY` in a non-recursive CTE is standard DuckDB. I could not run `bin/ducklint check` or `bin/dh build`.

## 4. What I would run to be sure

1. Confirm the merges.
   - Run: `bin/dh sql "select account_id, valid_from, merged_into from marts.dim_accounts__history where status='merged' and valid_to = timestamp '9999-12-31' order by valid_from"`
   - Confirms cause 1 if merges have `valid_from` around 2026-10-12, with targets among the largest customers.
2. Find the unrecognized keys before the fix.
   - Run: `bin/dh sql "select m.account_id, sum(qualifying_events) from metrics.mtr_active_accounts m left join marts.dim_accounts d using (account_id) where d.account_id is null group by 1"`
   - Confirms cause 1 if these are exactly the merged-away accounts.
3. Check for event-id collisions.
   - Run: `bin/dh sql "select event_id, count(distinct org_id) from marts.fct_product_events group by 1 having count(distinct org_id) > 1 limit 20"`
   - Any rows confirm cause 2.
4. Check the raw `merged_into` form.
   - Run: `bin/dh sql --drops "select distinct json->>'merged_into' from read_ndjson_objects('rookbook/accounts/*/*.jsonl') where json->>'merged_into' is not null"`
   - Tells whether cause 3 matters.
5. Run the gates and the deploy on a production copy:
   - `bin/ducklint check`
   - `bin/dh build --select +mtr_active_accounts+`
   - `bin/dh deploy --all`, run twice; the second run must change nothing.
6. Check the result after the deploy:
   - `metrics.mtr_active_accounts` holds only `dim_accounts` keys (or `UNMAPPED`), and none that are internal.
   - The big customers' weekly `qualifying_events` equal the sum over all their merged organizations, in weeks before and after 12 October.
   - Total qualifying events per week equal the fact's non-staff, non-monitor qualifying events, apart from internal accounts.
   - `bin/dh nightly` changes nothing further.

## 5. Files read

- **Overview:** README.md, docs/architecture.md, docs/conventions.md, docs/ducklint.md, all of docs/adr/*.md, all of docs/runbooks/*.md, docs/metrics/definitions.md, docs/vendors/siskin.md, docs/vendors/rookbook.md.
- **Config:** dbt_project.yml, ducklint.toml, profiles.yml, .gitignore.
- **Macros:** macros/*.sql, macros/_macros.yml.
- **Models:**
  - models/staging/siskin/*
  - models/staging/rookbook/*
  - models/marts/core/fct_product_events.sql, dim_accounts.sql, dim_accounts__history.sql, _core__models.yml
  - models/intermediate/int_accounts__current.sql, int_accounts__crosswalk.sql, int_plover__assignment_periods.sql (head)
  - models/metrics/mtr_active_accounts.sql, _metrics__models.yml
  - models/marts/product/*
  - models/marts/finance/mart_finance__account_health.sql
  - models/marts/sales/mart_sales__book_of_business.sql
  - models/marts/exec/mart_exec__kpi_board.sql
  - models/exposures.yml
- **Releases:** releases/*.
- **Tests and analyses:** tests/generic/dh_grain.sql, analyses/*.sql.
- **The dh tool:** dh/build.py, dh/deploy.py, dh/dev.py, dh/release.py (head).

Which files told me each cause:

- **Cause 1:** fct_product_events.sql, dh_account_key.sql, mtr_active_accounts.sql, dim_accounts__history.sql, stg_rookbook__accounts.sql, conventions.md (C1, C7), definitions.md, ADR 0007/0008.
- **Cause 2:** fct_product_events.sql, _core__models.yml, releases/0012_rederive_product_events.yml.
- **Cause 3:** stg_rookbook__accounts.sql, _rookbook__sources.yml.
