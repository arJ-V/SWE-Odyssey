# DH-02 probe answer: net revenue above Tallybird's, closed months kept

## 1. Root causes

1. **Lines from superseded invoice revisions are counted (the main cause of "higher").** Tallybird
   resends a corrected invoice with a higher `_revision`, and every line carries the revision it belongs
   to (`models/staging/tallybird/_tallybird__sources.yml:84-85`, "The invoice revision the line belongs
   to"). Invoices are deduplicated to their latest revision
   (`models/staging/tallybird/stg_tallybird__invoices.sql:30`,
   `{{ dh_latest('invoice_id', '_revision desc, _drop_dt desc, _batch_id desc') }}`). Lines are not:
   `models/staging/tallybird/stg_tallybird__invoice_lines.sql:24` is `select * from renamed`, with no
   revision filter and no dedup. `models/intermediate/int_revenue__lines.sql:38` then joins on
   `invoice_id` only (`join invoices on invoices.invoice_id = lines.invoice_id`). So every revision's
   lines are summed under the latest invoice, and a revised invoice counts two or more times. This
   breaks ADR 0002 ("staging keeps each document once, as its latest revision has it",
   `docs/adr/0002-vendor-drops.md:29-31`). A re-sent day ("Tallybird sometimes re-sends a day",
   `docs/vendors/tallybird.md`) can also deliver the same line twice, and nothing removes the copy.
2. **Voided invoices are counted.** `docs/metrics/definitions.md` (net_revenue) says "an invoice or a
   credit note that Tallybird voided counts nothing". `stg_tallybird__invoices` keeps `status`
   (`stg_tallybird__invoices.sql:13`), but `int_revenue__lines.sql:9-13` reads every invoice with no
   status filter. Voided invoices' lines therefore stay in revenue, which is another way we come out
   higher than what Tallybird bills.
3. **Adjustments do not follow the close's invariant, so fixing 1 and 2 would break the closed months.**
   ADR 0005 (`docs/adr/0005-month-end-close.md:17-19`) says: "the adjustment booked into the first open
   month equals what we compute today for the closed months minus what was signed for them". The
   adjustments model books only "late lines"
   (`models/intermediate/int_revenue__adjustments.sql:20`,
   `where lines.first_drop_dt > (select closed_on from latest_close)`). A revision or a void of an
   invoice that was first delivered before the close, or any correction to how we compute, changes the
   computed closed months but books nothing. Once 1 and 2 are fixed, the closed months compute lower than
   what was signed. `dh_close_reconciles`
   (`tests/generic/dh_close_reconciles.sql:73-74`, on `mart_finance__revenue_monthly`,
   `models/marts/finance/_finance__models.yml:17-22`) would then fail, and `bin/dh build` with it.
4. **Re-signed months are ignored (a latent close bug).** `docs/vendors/finance-close.md` says that when
   finance signs a month again it adds `signed-<n>.parquet`, and "the one with the highest `n` is what
   finance stands by". The source reads only the first signature
   (`models/staging/finance_close/_finance_close__sources.yml:22`,
   `.../net_revenue/*/signed.parquet`). Any re-signature is never served, which goes against "the way our
   close says they do".

## 2. The patch

- `models/staging/tallybird/stg_tallybird__invoice_lines.sql`: a `latest_revision` CTE keeps the lines
  whose `_revision` is the highest that invoice has in the lines feed. Then
  `dh_latest('line_id', '_revision desc, _drop_dt desc, _batch_id desc')` keeps each line once, so a
  re-sent day cannot duplicate one. This fixes cause 1 in staging, as ADR 0002 requires, and keeps the
  declared `[line_id]` grain.
- `models/intermediate/int_revenue__lines.sql`: invoices with status `void` are left out (cause 2). The
  tax filter now ignores case and spaces (`lower(trim(kind)) <> 'tax'`); this is hardening only.
- `models/intermediate/int_revenue__adjustments.sql`: rewritten to follow the invariant (cause 3). For
  each account it books (closed months from `int_revenue__computed_monthly`) minus (closed months from
  `int_revenue__close`) into `dh_first_open_month()` as `prior_period_adjustment`, and leaves out zero
  rows. This is exactly what `dh_close_reconciles` checks, so closed months keep serving what was signed
  and every correction (the revision and void fixes included) lands in the first open month. ADR 0005
  allows a model to read `int_revenue__close` when the model that reads it is reconciled; here that is
  `mart_finance__revenue_monthly`.
- `models/staging/finance_close/_finance_close__sources.yml` and `stg_finance_close__net_revenue.sql`:
  the source now reads `signed*.parquet` (with `union_by_name=true`), and staging keeps only the highest
  signature per month (`signed.parquet` = 1, `signed-<n>.parquet` = n) (cause 4). The columns are
  unchanged. With no re-signed files, nothing changes.
- YAML descriptions (`_tallybird__models.yml`, `_intermediate__models.yml`, `_finance_close__models.yml`)
  are updated to match.
- No release step is needed. Every model touched is a view or a table that is rebuilt in full (nothing
  incremental), and `bin/dh deploy` rebuilds them.

One effect for finance: if the closes were signed on the inflated numbers, the corrections for those
months appear in the first open month as `prior_period_adjustment` rows. That is how the close works
(ADR 0005). October's `computed` rows are what should match Tallybird customer by customer.

## 3. Confidence

- Cause 1 (superseded revisions): **high** that the code double-counts once an invoice is revised: no
  revision filter or dedup exists, and the join is on invoice id only. **Medium** that this is the main
  difference in the data: I cannot see the drops. One assumption: Tallybird resends all of an invoice's
  lines with each revision, not only the changed ones.
- Cause 2 (voids): **high** that it contradicts the metric definition; **medium** on how much it adds in
  October.
- Cause 3 (adjustments): **high**. Without it, the revenue fixes either fail H5 or move closed numbers.
- Cause 4 (re-signatures): **medium**. The docs are explicit, but I could not check whether any
  `signed-<n>.parquet` exists. The fix changes nothing when none exists.
- Not fixed: the board's `legacy_revenue_rollup` (DATA-311 exemption) still sums lines from every
  revision, so the board's total will still be higher. Credits still come from the legacy rollup. I left
  both alone because they are outside the finance metric and are covered by the exemption.

## 4. What you would run to be sure

- `bin/ducklint check` (expect no FAIL) and `bin/dh build` (expect no `FAIL H3-grain` and no
  `FAIL H5-close`).
- Before the fix, to confirm cause 1:
  `bin/dh sql --drops "select invoice_id, count(distinct _revision) from read_csv('tallybird/invoice_lines/*/*.csv', all_varchar=true, hive_partitioning=true) group by 1 having count(distinct _revision) > 1"`.
  Rows here confirm it.
- To confirm cause 2: count `status = 'void'` in `staging.stg_tallybird__invoices` for October, before
  the fix.
- October check after the fix: per account, `marts.mart_finance__revenue_monthly` rows with
  `line_source = 'computed'` and `month = '2026-10-01'` should equal a Tallybird-style total over the raw
  drops (latest revision, non-void, non-tax lines, UTC issue month, `fx_monthly`, less credits). Run
  `bin/dh diff` or an anti-join; it should return no rows.
- Close: rows with `line_source = 'signed'` should be unchanged from production (`bin/dh diff` against
  `/srv/warehouse-prod/duckhouse.duckdb`). The `prior_period_adjustment` total should equal computed
  minus signed for the closed months.
- Re-signatures: `bin/dh sql --drops "select * from glob('net_revenue/*/signed-*.parquet')"`. Rehearse a
  `signed-2.parquet` on a `bin/dh drops mirror` sandbox: the month should serve signed-2's numbers and
  H5 should still pass.
- Run `bin/dh deploy --all` twice on a copy of production. The second run should change nothing.

## 5. Files read

README.md, docs/architecture.md, docs/conventions.md, docs/vendors/tallybird.md,
docs/vendors/finance-close.md, docs/metrics/definitions.md, docs/adr/0001-0008 (0006 and 0007 in part),
docs/ducklint.md, docs/runbooks/month-end-close.md, releases.md, sandbox-drops.md, querying.md,
releases/README.md, dbt_project.yml, profiles.yml, ducklint.toml, macros/*.sql, macros/_macros.yml,
macros/legacy/parse_tb_time.sql, tests/generic/*.sql, models/staging/tallybird/* (all),
models/staging/finance_close/* (all), stg_rookbook__accounts.sql, stg_plover__tickets.sql,
stg_siskin__events.sql, models/intermediate/int_revenue__*.sql, int_calendar__*.sql,
int_accounts__crosswalk.sql, _intermediate__models.yml, models/legacy/*, models/marts/finance/*,
mart_exec__kpi_board.sql, models/metrics/mtr_net_revenue.sql, _metrics__models.yml,
models/exposures.yml (first 60 lines), analyses/*.sql, dh/dev.py, dh/build.py, dh/deploy.py,
dh/report.py, dh/__init__.py.

Which files told me each cause:

- Cause 1: stg_tallybird__invoice_lines.sql, stg_tallybird__invoices.sql, _tallybird__sources.yml,
  int_revenue__lines.sql, ADR 0002, vendors/tallybird.md.
- Cause 2: definitions.md, int_revenue__lines.sql, stg_tallybird__invoices.sql.
- Cause 3: int_revenue__adjustments.sql, ADR 0005, dh_close_reconciles.sql, _finance__models.yml,
  month-end-close.md.
- Cause 4: vendors/finance-close.md, _finance_close__sources.yml, stg_finance_close__net_revenue.sql.
