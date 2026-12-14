# DH-02 probe answer: net revenue higher than Tallybird; closed months must keep reconciling

## 1. Root causes

1. **Lines of superseded invoice revisions are counted.** Tallybird re-sends an invoice with a higher
   `_revision` when it corrects it, and the lines feed carries the revision each line belongs to, but
   lines staging keeps every delivered line of every revision:
   - `models/staging/tallybird/stg_tallybird__invoice_lines.sql:12`: `cast(_revision as integer) as _revision,`
   - `models/staging/tallybird/stg_tallybird__invoice_lines.sql:24`: `select * from renamed` (no
     revision filter and no `dh_latest`). Compare `stg_tallybird__invoices.sql:30`:
     `{{ dh_latest('invoice_id', '_revision desc, _drop_dt desc, _batch_id desc') }}`.
   - `models/intermediate/int_revenue__lines.sql:38`: `join invoices on invoices.invoice_id = lines.invoice_id`.
     The join is on the invoice alone, so a corrected invoice's old and new lines are both summed.
   - The rule it breaks is in `docs/adr/0002-vendor-drops.md` ("Revisions": staging keeps each document
     once, as its latest revision has it). The source YAML says the same thing about the lines
     (`_tallybird__sources.yml:84-85`, "The invoice revision the line belongs to").
   - The effect is over-counting for every customer with a corrected invoice, which matches "higher
     for many customers".
2. **Lines of voided invoices are counted.**
   - `models/intermediate/int_revenue__lines.sql:5`: `where kind <> 'tax'` is the only filter, and
     nothing reads `invoices.status` (`void` is one of its values, `_tallybird__models.yml:36`).
   - `docs/metrics/definitions.md:8-9` says: "an invoice or a credit note that Tallybird voided counts
     nothing".
   - Tallybird's own report leaves voided invoices out, so we come out higher.
3. **The prior-period adjustment does not follow ADR 0005's invariant.** This is what "closed months
   must keep working the way our close says" depends on.
   - `models/intermediate/int_revenue__adjustments.sql:20`:
     `where lines.first_drop_dt > (select closed_on from latest_close)`. It books only invoices of
     closed months that were first delivered after the latest close.
   - ADR 0005 (`docs/adr/0005-month-end-close.md`) requires, for every account, booked = computed
     today for the closed months − signed. `tests/generic/dh_close_reconciles.sql` (final `where`)
     enforces this with severity error on `mart_finance__revenue_monthly`
     (`_finance__models.yml:17-22`).
   - Once causes 1 and 2 are fixed, the closed months compute to less than was signed, because finance
     signed the over-counted numbers. A correction or void of an existing invoice also keeps its old
     `first_drop_dt`, so this model would book nothing for it, and `bin/dh build` would fail H5-close.
4. **When finance signs a month again, the warehouse ignores the new signature.**
   - `models/staging/finance_close/_finance_close__sources.yml:22`:
     `read_parquet('{{ env_var('DH_CLOSE_ROOT') }}/net_revenue/*/signed.parquet', ...)`.
   - `docs/vendors/finance-close.md` says finance adds `signed-<n>.parquet` when it signs a month again,
     and "the one with the highest `n` is what finance stands by". Only the first signature is read, so
     a closed month that finance has signed again would be served from the wrong numbers.

## 2. The patch

- `models/staging/tallybird/stg_tallybird__invoice_lines.sql`
  - Keeps only the lines of each invoice's latest delivered revision
    (`qualify _revision = max(_revision) over (partition by invoice_id)`).
  - Then keeps one row per `line_id` with `dh_latest('line_id', '_revision desc, _drop_dt desc, _batch_id desc')`,
    in case Tallybird re-sends a day.
  - The revision is taken from the lines themselves, not by joining the invoice header. An invoice
    revision that re-sends no lines (for example a status change) therefore keeps its newest lines
    instead of losing them all.
- `models/intermediate/int_revenue__lines.sql`: adds `where invoices.status is distinct from 'void'`.
  The status is that of the invoice's latest revision, because invoices staging already keeps only the
  latest revision.
- `models/intermediate/int_revenue__adjustments.sql`
  - Rewritten as the ADR 0005 invariant: per account, the sum of `int_revenue__computed_monthly` over
    the closed months, minus the sum of `int_revenue__close` over the closed months.
  - The difference is booked into `dh_first_open_month()` as `prior_period_adjustment`, with rows of
    zero left out (`having sum <> 0`).
  - Everything that moves a closed month after its close is covered: late invoices, corrections,
    voids, a new signature, and the one-off correction of this bug.
  - This matches the test exactly, because the test uses the same two models over the same closed
    months, and decimal sums are exact.
  - The model reads `int_revenue__close`; the mart that reads it carries `dh_close_reconciles`, which is
    what ADR 0005 asks for.
- `models/staging/finance_close/_finance_close__sources.yml`
  - The glob becomes `net_revenue/*/signed*.parquet`, with `union_by_name=true`.
- `models/staging/finance_close/stg_finance_close__net_revenue.sql`
  - Derives `signature` from the file name: 1 for `signed.parquet`, n for `signed-<n>.parquet`.
  - Ignores any other file the glob matches.
  - Keeps only the month's highest signature (`qualify signature = max(signature) over (partition by month)`).
    Each signature is the whole month, so an account that is missing from the latest signature does
    not fall back to an older one. The `[month, account_id]` grain still holds.
- YAML descriptions:
  - `_tallybird__models.yml`, `_intermediate__models.yml`, `_finance_close__models.yml` (this one also
    documents the new `signature` column).
  - The column lists and grains are unchanged.
- `docs/runbooks/month-end-close.md`: describes re-signatures and what the adjustment is.
- No release step is needed. Every relation touched is a staging view or an intermediate or mart table
  that each deploy rebuilds. There are no incremental facts on this path, and the column contracts of
  `mart_finance__revenue_monthly` are unchanged. No ducklint exemption is added or orphaned:
  `int_revenue__credits` still reads the legacy rollup under DATA-311.

Effect on the data:
- October's `computed` rows (and any other open month's) drop the old-revision and voided lines, so
  they should match Tallybird's report customer by customer.
- Closed months still serve exactly what finance signed (its latest signature).
- The amount by which the closed months were over-counted is booked once, as negative
  `prior_period_adjustment` rows in the first open month.
- `mtr_net_revenue` sums every `line_source` per month and account. So for October, the metric equals
  the computed amount (which should match Tallybird) plus those adjustments, as ADR 0005 requires.

## 3. Confidence

1. Superseded revision lines: **medium-high**.
   - For: ADR 0002, the source YAML and the asymmetry with invoices staging all point here.
   - Unknown: I cannot see the drops, so I don't know whether line ids change per revision. If they do,
     today's `dh_grain` on `line_id` passes and the over-count is silent. If they don't, the build
     currently fails on grain.
   - The patch handles both cases.
2. Voided invoices: **medium-high**. The definition is explicit and the code has no status filter. I
   don't know how many voided invoices October holds.
3. Adjustment invariant: **high** that it is needed. Any change to how closed months compute breaks
   `dh_close_reconciles` under the current late-lines logic, and the rewrite equals the test's own
   formula.
4. Re-signatures: **medium**. The behaviour is documented and the code ignores it, but I cannot see
   whether a `signed-<n>.parquet` exists in the close root today. If none does, the change has no
   effect.

Not changed, but worth checking:
- **Credits.** They still come from `legacy_revenue_rollup`, which has these differences from the
  definition:
  - it uses the month as Tallybird writes it, not UTC (`parse_tb_time`);
  - it counts every delivered row of a credit note, including the non-voided earlier delivery of a
    credit note that was voided later, and repeated deliveries;
  - all of these push our numbers lower or shift them between months, not higher, so they do not
    explain this report.
  - I did not move credits to a new staging source, because the `credit_notes` columns beyond the
    five that legacy reads are unknown, so I could not declare an id or revision column without
    seeing the files.
- **Clock.** I also could not verify that Tallybird really writes `issued_at` in Europe/Dublin time
  (ducklint cannot check clocks against data).

## 4. What I would run to be sure

- Duplicate or revised lines:
  - `bin/dh sql --drops "select invoice_id, count(distinct _revision) r, count(*) n, count(distinct line_id) l from read_csv('tallybird/invoice_lines/*/*.csv', all_varchar=true) group by 1 having r > 1 or n > l"`
  - Rows here confirm cause 1.
- Voided invoices:
  - `bin/dh sql "select status, count(*) from staging.stg_tallybird__invoices where issued_at_utc >= '2026-10-01' group by 1"`
  - Rows with status `void` confirm cause 2.
- Re-signatures:
  - `bin/dh sql --drops "select filename, count(*) from read_parquet('net_revenue/*/signed*.parquet', filename=true) group by 1"`
  - Any `signed-<n>` file confirms cause 4.
- Before and after:
  - Run `bin/dh sql "select account_id, sum(net_revenue_usd) from marts.mart_finance__revenue_monthly where month='2026-10-01' and line_source='computed' group by 1 order by 1"`
    and compare it with Tallybird's October report (lines without tax, by customer, voided invoices
    excluded, less credits). It should agree after the patch and be higher before it.
- Gates:
  - `bin/ducklint check`, then `bin/dh build`. Expect no FAIL lines; in particular H5-close on
    `mart_finance__revenue_monthly` and H3-grain on `stg_tallybird__invoice_lines` and
    `stg_finance_close__net_revenue` should pass.
- Closed months:
  - `bin/dh sql "select month, line_source, sum(net_revenue_usd) from marts.mart_finance__revenue_monthly group by all order by all"`
  - Closed months should be unchanged and equal the latest signatures, and the first open month
    should carry `prior_period_adjustment` rows.
- A late or corrected invoice:
  - Rehearse on `bin/dh drops mirror --to .sandbox/x`: add a corrected (`_revision`+1) closed-month
    invoice with its lines, and a `signed-2.parquet`.
  - Then `bin/dh build` should still reconcile.
- Release:
  - Run `bin/dh deploy --all` on a copy of production, then run it again; the second run must change
    nothing.

## 5. Files read

All paths are relative to the repository root.

- Top level: `README.md`, `dbt_project.yml`, `ducklint.toml`, `.gitignore`
- Docs:
  - `docs/architecture.md`, `docs/conventions.md`, `docs/ducklint.md`, `docs/metrics/definitions.md`
  - `docs/vendors/tallybird.md`, `docs/vendors/finance-close.md`
  - `docs/adr/0001`, `0002`, `0003`, `0004`, `0005`, `0008`, and the first lines of `0007`
  - `docs/runbooks/` (all files)
- Revenue models:
  - `models/intermediate/int_revenue__lines.sql`, `int_revenue__adjustments.sql`,
    `int_revenue__close.sql`, `int_revenue__computed_monthly.sql`, `int_revenue__credits.sql`
  - `models/metrics/mtr_net_revenue.sql`
  - `models/marts/finance/*.sql` and `_finance__models.yml`
- Other intermediate models: `models/intermediate/int_calendar__months.sql`,
  `int_calendar__business_date.sql`, `int_accounts__crosswalk.sql`, `int_accounts__current.sql`,
  `int_subscriptions__periods.sql`, `_intermediate__models.yml`
- Staging: `models/staging/tallybird/*` (all), `models/staging/finance_close/*` (all)
- Legacy and the board: `models/legacy/*` (all), `models/marts/exec/mart_exec__kpi_board.sql`,
  `models/metrics/_metrics__models.yml`, `models/exposures.yml`
- Macros: `macros/*.sql`, `macros/legacy/parse_tb_time.sql`, `macros/_macros.yml`
- Tests: `tests/generic/*.sql`
- Tooling: `dh/__init__.py`, `dh/build.py`, `dh/dev.py`, `dh/drops.py`, `dh/report.py`
- Other: `releases/README.md`, `seeds/_seeds.yml`, the head of `seeds/fx_monthly.csv`,
  `analyses/mrr_from_invoices.sql`

Files that told me each cause:

1. `stg_tallybird__invoice_lines.sql`, `stg_tallybird__invoices.sql`, `int_revenue__lines.sql`, ADR 0002,
   `_tallybird__sources.yml`, `docs/vendors/tallybird.md`
2. `int_revenue__lines.sql`, `docs/metrics/definitions.md`, `_tallybird__models.yml`
3. `int_revenue__adjustments.sql`, ADR 0005, `tests/generic/dh_close_reconciles.sql`,
   `_finance__models.yml`, `docs/runbooks/month-end-close.md`
4. `_finance_close__sources.yml`, `stg_finance_close__net_revenue.sql`, `docs/vendors/finance-close.md`
