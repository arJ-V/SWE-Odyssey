# DH-02 probe answer: net revenue higher than Tallybird's report

## 1. Root causes

1. **Lines from superseded invoice revisions, and re-sent copies, are all counted.** Tallybird sends an
   invoice's lines again with each revision (`_revision` on the lines is "The invoice revision the line
   belongs to", `models/staging/tallybird/_tallybird__sources.yml:84-85`) and sometimes re-sends a day
   (`docs/vendors/tallybird.md`, "Tallybird sometimes re-sends a day"). Staging deduplicates invoices
   to their latest revision but does nothing to their lines:
   - `models/staging/tallybird/stg_tallybird__invoices.sql:30`:
     `{{ dh_latest('invoice_id', '_revision desc, _drop_dt desc, _batch_id desc') }}`
   - `models/staging/tallybird/stg_tallybird__invoice_lines.sql:24`: `select * from renamed`
     (no revision filter, no dedup)
   - `models/intermediate/int_revenue__lines.sql:38`:
     `join invoices on invoices.invoice_id = lines.invoice_id` joins on the invoice only, so every
     revision's lines are added to the one kept invoice.

   Any customer with a corrected invoice is overstated by the lines of every earlier revision. ADR 0002
   (`docs/adr/0002-vendor-drops.md`, "Revisions") requires staging to keep each document once, as its
   latest revision has it. The model's own description, "Invoice lines as Tallybird delivers them"
   (`_tallybird__models.yml:57`), shows that this was never done.

2. **Voided invoices are counted.** `docs/metrics/definitions.md` says "an invoice or a credit note
   that Tallybird voided counts nothing". `int_revenue__lines.sql` has no status filter (lines 37-40,
   nothing filters `invoices.status`), but `status` can be `void`
   (`_tallybird__models.yml:36`, "open, paid, void or uncollectible").

3. **The close adjustment only catches late invoices.** When causes 1 and 2 are fixed, closed months
   compute lower than what finance signed. ADR 0005 and `tests/generic/dh_close_reconciles.sql` (the
   `booked = computed - signed` check, used at `models/marts/finance/_finance__models.yml:17-22`) say
   that difference must be booked, per account, as `prior_period_adjustment` in the first open month.
   But `models/intermediate/int_revenue__adjustments.sql:20` books only
   `where lines.first_drop_dt > (select closed_on from latest_close)`, which is invoices first
   delivered after the latest close. It misses revisions, voids, credits and re-mapped customers in
   closed months. Without a change here, H5-close would fail on `bin/dh build` once causes 1 and 2
   are fixed, and the closed months would not "keep working the way our close says".

4. **Months finance signed again are served from the old signature (closed-month correctness).**
   `docs/vendors/finance-close.md` says a re-signed month adds `signed-<n>.parquet`, and "the one with
   the highest `n` is what finance stands by". The source reads only the first signature:
   `models/staging/finance_close/_finance_close__sources.yml:22`:
   `read_parquet('{{ env_var('DH_CLOSE_ROOT') }}/net_revenue/*/signed.parquet', ...)`.
   This does not make October higher. It decides which closed numbers are served and which numbers
   the adjustment is reconciled against.

## 2. The patch

- `models/staging/tallybird/stg_tallybird__invoice_lines.sql`: adds a `revised` CTE that keeps only
  lines whose `_revision` is the highest the lines feed holds for their invoice. Then
  `dh_latest('line_id', '_revision desc, _drop_dt desc, _batch_id desc')` keeps each line once (the
  latest delivery), the same way `stg_tallybird__invoices` does. The declared grain `[line_id]` now
  holds even with re-sent days. Filtering on the lines' own maximum revision, not the invoice's, means
  an invoice revised only in status (with no new lines) keeps its lines.
- `models/staging/tallybird/_tallybird__models.yml`: corrects the description and documents
  `_revision`.
- `models/intermediate/int_revenue__lines.sql`: adds `where invoices.status <> 'void'`.
  `uncollectible` still counts, because it was billed.
- `models/intermediate/int_revenue__adjustments.sql`: rewritten to follow ADR 0005 literally. Per
  account, it takes what `int_revenue__computed_monthly` gives for the closed months, subtracts what
  `int_revenue__close` signed for them, and books the difference into `dh_first_open_month()` as
  `prior_period_adjustment` (non-zero rows only). Late invoices, which the old rule covered, are still
  caught. The total over every closed month stays right, because earlier adjustments are already in
  the later months' signatures. `dh_close_reconciles` therefore holds by construction.
  `mart_finance__revenue_monthly`, which reads this model, carries that test as ADR 0005 requires.
- `models/intermediate/_intermediate__models.yml`: updates the adjustment descriptions.
- `models/staging/finance_close/_finance_close__sources.yml` and
  `stg_finance_close__net_revenue.sql`: read `signed*.parquet` and keep only `signed.parquet` and
  `signed-<n>.parquet` (by regex on `filename`). `_signature` is set to n (1 for `signed.parquet`),
  and only the month's highest signature is kept. `_finance_close__models.yml` documents it.
- No release step. Every model changed is a staging view or an intermediate table, rebuilt on every
  deploy, and no incremental fact or stored row changes (ADR 0008).

## 3. Confidence

1. Superseded and re-sent lines: **high** that it is a real defect, and likely the main reason for
   "higher for many customers". **Medium** that it explains the whole gap, because I could not see
   the drops.
2. Voided invoices: **high** that it is a defect against the written definition. **Medium** on how
   much it contributes.
3. Adjustment: **high**. It follows from the ADR, the test, and the fact that fixes 1 and 2 change
   closed-month computed values.
4. Re-signed months: **medium**. It is documented behaviour the code ignores, but I cannot tell
   whether a `signed-2.parquet` exists in the close root. If none exists, the change does nothing.

Residual risks, not changed:
- Credits still come from `legacy_revenue_rollup` (DATA-311 waiver). It does not deduplicate
  credit-note revisions or re-sends, and it months credit notes on Tallybird's local clock, not UTC.
  Those errors would make us lower, not higher.
- The board's legacy rollup still double-counts revision lines.
- If Tallybird's revenue report does not subtract credit notes, finance's comparison would differ
  for reasons outside this fix.

## 4. What I would run to be sure

- `bin/dh sql --drops "select invoice_id, count(distinct _revision) r, count(*) n, count(distinct line_id) ids from read_csv('tallybird/invoice_lines/*/*.csv', all_varchar=true, hive_partitioning=true) group by 1 having r > 1 or n > ids"`:
  rows confirm cause 1. Then do the same by `line_id` and `dt` to detect re-sent days.
- `bin/dh sql "select status, count(*) from staging.stg_tallybird__invoices group by 1"`: any
  `void` confirms cause 2.
- Before and after the patch, compare per account for October:
  `select account_id, sum(net_revenue_usd) from marts.mart_finance__revenue_monthly where month = '2026-10-01' and line_source = 'computed' group by 1`.
  Check it against a per-customer sum of the latest revision's non-tax lines of non-void invoices
  issued in October UTC, straight from the drops. They should agree, and the "after" values should
  be lower for the customers finance flagged.
- `ls $DH_CLOSE_ROOT/net_revenue/*/`: a `signed-2.parquet` confirms cause 4. Then
  `bin/dh sql "select month, sum(net_revenue_usd) from intermediate.int_revenue__close group by 1"`
  should match the highest signature.
- `bin/ducklint check` and `bin/dh build`: no FAIL lines. H5-close passes, and H3-grain passes on
  `stg_tallybird__invoice_lines` and `stg_finance_close__net_revenue`.
- Rehearse on a mirror (`bin/dh drops mirror`): add a revision 2 of an invoice in a closed month, with
  a different amount, and a void. Build. The closed month should still show the signed value, and the
  first open month should carry a `prior_period_adjustment` equal to the difference. Then
  `rm -rf warehouse && bin/dh deploy --all` twice: the second run should change nothing.

## 5. Files read

README.md, dbt_project.yml, ducklint.toml, docs/architecture.md, docs/conventions.md,
docs/ducklint.md, docs/metrics/definitions.md, docs/vendors/tallybird.md,
docs/vendors/finance-close.md, docs/adr/0001, 0002, 0003, 0004, 0005, 0006, 0008,
docs/runbooks/month-end-close.md, releases.md, querying.md, sandbox-drops.md, nightly-runs.md,
new-vendor-feed.md, old-airflow-backfill.md, releases/README.md, dh/__init__.py, dh/build.py,
dh/deploy.py, dh/report.py, tests/generic/dh_close_reconciles.sql, dh_grain.sql, dh_no_overlap.sql,
macros (dh_minor_to_usd, dh_metric_filters, dh_latest, dh_drop_meta, clean_sentinel, to_utc_ts,
dh_calendar, _macros.yml, legacy/parse_tb_time), seeds/fx_monthly.csv, seeds/_seeds.yml,
models/staging/tallybird (all .sql and .yml), models/staging/finance_close (all),
models/intermediate (int_revenue__* all, int_calendar__months, int_calendar__business_date,
int_accounts__crosswalk, _intermediate__models.yml), models/legacy (all),
models/marts/finance (all .sql and .yml), models/marts/exec/mart_exec__kpi_board.sql,
models/metrics/mtr_net_revenue.sql, _metrics__models.yml, models/exposures.yml,
exports/support_weekly.yml, analyses/mrr_from_invoices.sql.

Which files told me each cause:
- Cause 1: stg_tallybird__invoice_lines.sql, stg_tallybird__invoices.sql, int_revenue__lines.sql,
  _tallybird__sources.yml, _tallybird__models.yml, docs/vendors/tallybird.md, ADR 0002.
- Cause 2: docs/metrics/definitions.md, int_revenue__lines.sql, _tallybird__models.yml.
- Cause 3: int_revenue__adjustments.sql, tests/generic/dh_close_reconciles.sql,
  _finance__models.yml, mart_finance__revenue_monthly.sql, ADR 0005, docs/runbooks/month-end-close.md.
- Cause 4: docs/vendors/finance-close.md, _finance_close__sources.yml,
  stg_finance_close__net_revenue.sql.
