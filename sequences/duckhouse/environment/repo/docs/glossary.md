# Glossary

The words this repository uses in a sense of its own, with where the rule behind each lives. Where a word has a
house rule, the rule is the source; this page only points at it.

## Accounts and time

**Account.** A customer as the CRM (Rookbook) holds it; its key is the CRM's `account_id`, `RB-` and six digits
(conventions C1). Every model past staging names accounts by this key.

**Account number.** The six digits of an account key without `RB-` and padding, as Plover and Siskin send it;
`dh_account_key()` turns it into a key (docs/vendors/plover.md, docs/vendors/siskin.md).

**`UNMAPPED`.** The account of a row no account matches. Kept, never dropped, so the vendor's totals and ours
reconcile (conventions C1).

**Our own accounts.** The company's accounts in the CRM (demos, sandboxes, QA: docs/vendors/rookbook.md).
Flagged in the models; the metrics leave them out through their `exclude_internal` filter (conventions C7).

**Today's accounts.** The accounts the CRM holds at the business date, as `dim_accounts` has them. Revenue
movements and receivables report money under them (ADR 0010, ADR 0011).

**Living accounts.** The accounts the CRM still holds, from the account history's current periods
(`mart_exports__living_accounts`); what every file for the CRM is keyed on (ADR 0013).

**Business date.** The latest day Tallybird delivered invoices; "today" everywhere in the warehouse. No model
reads the wall clock (conventions C4, ADR 0002).

**Reporting month.** A month from June 2026 to the business date's month, as its first day (conventions C2,
`int_calendar__months`).

**Measured instant.** The instant a month is measured at: its last instant, or the end of the business date for
the month in progress (`int_movements__months.measured_at_utc`, ADR 0010).

**Week.** The Monday of the ISO week, in UTC (conventions C2).

**Period.** A half-open interval `[valid_from, valid_to)` of naive UTC instants; an open one ends at
`9999-12-31 00:00:00` (conventions C2). Periods of one key never overlap (`dh_no_overlap`).

**History.** Periods per key derived from dated drops at every build, never from snapshots (ADR 0006):
`dim_accounts__history`, `int_plover__assignment_periods`, `mart_sales__territory_history`.

## Vendors' files

**Drop.** A vendor's file under the drop root, `<vendor>/<feed>/dt=YYYY-MM-DD/<batch>` (ADR 0002). Read-only.

**Partition.** One `dt=` folder of a feed: what a vendor delivered for a day.

**Drop metadata.** `_drop_dt`, `_batch_id`, `_source_file`, carried by every staging model (`dh_drop_meta()`).

**Re-send.** A vendor delivering a day again. Tallybird re-sends whole days (docs/vendors/tallybird.md).

**Re-export.** A vendor replacing an old partition's file. Reaches an incremental fact at the weekend backfill,
not on a nightly run (ADR 0007).

**Revision.** A vendor's corrected version of a document (`_revision`). Staging keeps each document once, as its
latest revision has it (ADR 0002).

**Landing, landing window.** The drop root as the vendor keeps it. Siskin keeps 35 days of event files; the
other vendors keep everything (ADR 0007, ADR 0009). `bin/dh status` shows each fact's window.

**Sentinel.** A vendor's value for "nothing" (`-999`, `N/A`, ...), declared in `dh_sentinels` and cleaned only by
`clean_sentinel()` (ADR 0002).

**Clock.** How a vendor writes time: a zone and a format, declared in `dh_clocks`; read only by `to_utc_ts()`
(ADR 0002).

**Freshness.** Whether a feed's newest partition is recent enough as of the business date (ADR 0014,
`bin/dh freshness`).

## Running the warehouse

**Production's warehouse.** The DuckDB file production runs on (`DH_PROD_WAREHOUSE`, read-only here). The only
copy of fact rows older than their landing window (ADR 0007, ADR 0009).

**Working copy.** `warehouse/duckhouse.duckdb`: a copy of production's warehouse that `bin/dh deploy --all`
makes when there is none, and deploys on. `rm -rf warehouse && bin/dh deploy --all` starts again.

**Dev warehouse.** A warehouse built from nothing over the landing, with no history and no release steps
(`bin/dh dev-warehouse`). Fine for development; never a stand-in for production.

**Sandbox, mirror.** `.sandbox/`, git-ignored, for rehearsals: copies of production's warehouse, and mirrors of
the drops (`bin/dh drops mirror`) to edit (docs/runbooks/sandbox-drops.md). Deleted when done
(docs/runbooks/cost.md).

**Nightly run.** `bin/dh nightly`: tables rebuilt, incremental facts take the new drops; recorded in `ops.runs`
(docs/runbooks/nightly-runs.md).

**Incremental fact.** A fact that adds each night's drops to the rows it holds instead of rebuilding: filters on
arrival with `late_window_days` of lookback, keys on the vendor's identity of a record, deduplicates the batch
(ADR 0007, conventions C8).

**Weekend backfill.** `bin/dh backfill`: re-derives an incremental fact over its landing window with the fact's
full-build branch, and swaps those rows in; recorded in `ops.runs` (ADR 0007).

**Backfill guard.** The backfill's refusal to swap in a partition that now holds fewer rows than the fact loaded
from it (ADR 0007, docs/runbooks/nightly-runs.md). `--force` skips it and loses those rows.

**Deploy.** `bin/dh deploy`: seeds, release steps and the models on top of production, then exports
(docs/runbooks/releases.md). The release.

**Release step.** A numbered file in `releases/` that changes rows production already holds, applied once,
in order, everywhere (ADR 0008). `pre` steps run before the models are built, `post` after.

**Ledger.** `ops.releases`: every release step applied, with its number, name and checksum (ADR 0008). With
`ops.runs`, every nightly run, backfill and deploy, it is how anyone learns what production did (`bin/dh
status`, `bin/dh runs`, `bin/dh releases`). Kept for good (ADR 0009).

## The close

**Close.** Finance's month-end: it signs a month's numbers a few days after the month ends and adds the month to
its calendar (ADR 0005, docs/runbooks/month-end-close.md, docs/vendors/finance-close.md).

**Closed month, open month.** A month in finance's calendar, served from what finance signed; a month not yet in
it, computed. The **first open month** is the earliest open one.

**Signed.** What finance signed for a month, per account, in the close directory. Never changed by the
warehouse.

**Prior-period adjustment.** A row in the first open month (`line_source` `prior_period_adjustment`) carrying,
per account, what the closed months compute to today less what was signed: the close's invariant
(ADR 0005, `dh_close_reconciles`).

**Restatement.** A change that moves a number someone already has (docs/runbooks/restatements.md).

## Rules and gates

**Layer.** Staging, intermediate, core, marts, metrics, legacy: in the path and the name (ADR 0001).

**Grain.** What one row of a model is: `meta.grain`, proved by the `dh_grain` test (ADR 0003).

**Contract.** An enforced dbt contract: every column with its type, checked at build (ADR 0003). Finance marts,
every `fct_` model and every model shaped for one export have one.

**House test.** A test of the house's generic tests (`tests/generic/`: `dh_grain`, `dh_no_overlap`,
`dh_close_reconciles`); `bin/dh build` prints one line per failing one.

**Unit test.** A dbt unit test: a rule shown on made-up rows, in YAML (ADR 0014). `bin/dh test --unit`.

**Audit schema.** Where dbt stores each data test's failing rows (`audit`); `bin/dh audit` reads it (ADR 0014).

**ducklint.** The house rules as a gate, from the toolchain's `ducklint` package (docs/ducklint.md).
`bin/ducklint check`.

**Exemption, waived.** A ducklint finding excused, with an owner, a ticket and an expiry, in `ducklint.toml`; it
prints as `WAIVED` (docs/ducklint.md).

**DATA-311.** The ticket that retires the legacy revenue rollup; the exemptions that let the board read it
name it.

**Hook.** A dbt `pre_hook` or `post_hook`. May only `set` or `analyze` (ADR 0008, ducklint `H1-hook`).

**Lineage.** What a model reads and what reads it, from the manifest (`bin/dh lineage`, ADR 0014).

## Metrics, dashboards and files

**Metric.** A number with one definition: one `mtr_<metric>` model and a registry entry with its period,
filters and owner (ADR 0004, docs/metrics/definitions.md).

**Exposure.** A dashboard or a file declared in YAML with the models and columns it reads (ADR 0004, ADR 0013).
A mart is exposed or `meta.internal: true`.

**Export, spec.** A file the warehouse sends, and its `exports/<name>.yml` (ADR 0013,
docs/runbooks/export-contracts.md).

**Lake.** Where exports are written (`DH_LAKE_ROOT`, `.lake/` in a working copy).

**Board pack.** Finance's monthly pack for the board, assembled from the `board_pack` export.

## Revenue and growth

**Net revenue.** Docs/metrics/definitions.md, `net_revenue`.

**MRR, ARR.** Monthly recurring revenue (docs/metrics/definitions.md, `mrr`); ARR is twelve times it. Revenue
movements read it from one basis (ADR 0010).

**Movement.** How an account's MRR got from one month's close to the next: `new`, `expansion`, `contraction`,
`churn`, `reactivation`, `fx`, `unattributed`, and `opening_balance` in the first month (ADR 0010).

**Logo.** An account counted as a customer in a month: active in the CRM at the month's end, and billed for a
subscription in it (ADR 0010).

**NRR, GRR.** Net and gross revenue retention over a window, on the cohort with MRR at its start (ADR 0010).

**Cohort.** The accounts that first became logos, or first had MRR, in a month (ADR 0010).

## Receivables

**Aging, bucket.** What is owed by days past due: current, 1-30, 31-60, 61-90, over 90 (ADR 0011,
`int_ar__aging_buckets`).

**Payment terms.** Days from issue to due, by the contract template the CRM segment names (`int_ar__payment_terms`).

**Roll-forward.** Opening balance plus invoiced, less collected and credited, is the closing balance (ADR 0011).

**Allowance.** The bad-debt reserve on the revenue part of what is owed (ADR 0011).

**DSO.** Days sales outstanding (`mart_receivables__dso`).

**Collections ladder, credit hold.** The stages a past-due invoice climbs; an account with an invoice in the last
stage, or one marked uncollectible, is on credit hold (ADR 0011, `int_ar__collection_stages`).

**Deferred revenue.** Billed and not yet earned; a line is earned evenly over its billed period (ADR 0011).

## Product, customers, sales, support

**Qualifying event.** A Siskin event the catalog counts as activity (`seeds/siskin_event_catalog.csv`), from a
user who is neither our staff nor a Siskin monitor (docs/metrics/definitions.md, `active_accounts`).

**Staff, monitor.** Our own people using the product (`@corp.example` users) and Siskin's uptime monitors
(`synth-` users), flagged in staging (docs/vendors/siskin.md).

**Session.** A user's events until 30 minutes pass without one (ADR 0012).

**Engagement tier.** `power`, `core`, `casual`, `dormant` (or `none`): an account's product use at the business
date (ADR 0012, `mart_product__account_engagement`).

**Health score, band.** Customer success's 0-100 score, the weighted components, read in bands `at_risk`,
`watch`, `healthy` (docs/dictionary/cs.md).

**Churn risk.** Warning signs and their points, at the business date (`mart_cs__churn_risk`).

**Territory, coverage.** A region crossed with a sales segment; an account is `assigned` while the CRM holds it
and `released` once it leaves (`mart_sales__territory_history`).

**Book, quota, house.** The accounts an owner holds; the MRR they are expected to add in a quarter; the owner
credited with a movement on an account nobody held (docs/dictionary/sales.md).

**First-response target, resolution target, escalation.** Support's targets per priority, in elapsed hours
(`int_support__targets`).

**Handoff.** A ticket passed from one agent to another (`mart_support__agent_handoffs`).

## Writing things down

**ADR.** An architecture decision record in `docs/adr/`: a house rule with its context.

**Runbook.** How to operate something, as rules (`docs/runbooks/`).

**Postmortem.** A blameless write-up of an incident (`docs/postmortems/`).
