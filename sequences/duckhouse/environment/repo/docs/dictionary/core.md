# Data dictionary: staging, shared models, core, finance, the board and the metrics

The models every subsystem reads: staging (one per vendor feed), the shared intermediate models, core
(`models/marts/core/`), finance (`models/marts/finance/`), the board (`models/marts/exec/`), the metric layer
(`models/metrics/`), the legacy rollup and the seeds. Each subsystem's own models have their own page in this
folder. Column descriptions are in the YAML beside each model (`_<vendor>__models.yml`,
`_intermediate__models.yml`, `_core__models.yml`, `_finance__models.yml`, `_exec__models.yml`,
`_metrics__models.yml`, `_legacy__models.yml`, `seeds/_seeds.yml`); their unit tests are in `models/quality/`
(ADR 0014).

These models change more often than any other, and every change to them reaches readers in other
subsystems. Before changing one, list what reads it: `bin/dh lineage <model>` (with `--column <c>` for one
column), and `bin/dh explain <model>` for its grain, contract, tests and ADRs. The lists below say what each
model is, not who reads it; the manifest is the list of readers that stays right.

## Staging

Views, one per vendor feed, typed and cleaned by the source's declarations (ADR 0002), with the drop metadata
(`_drop_dt`, `_batch_id`, `_source_file`). The vendors' docs (docs/vendors/) say what each feed is; the sources
declare what each column holds.

| Model | Feed | One row is |
|---|---|---|
| `stg_tallybird__customers` | `tallybird/customers` | a customer as one day's full list has it (every day's list) |
| `stg_tallybird__invoices` | `tallybird/invoices` | an invoice, as its latest revision has it |
| `stg_tallybird__invoice_lines` | `tallybird/invoice_lines` | an invoice line |
| `stg_rookbook__accounts` | `rookbook/accounts` | an account as one day's export has it |
| `stg_siskin__events` | `siskin/events` | an event as Siskin delivered it, with `is_staff` and `is_monitor` |
| `stg_plover__tickets` | `plover/tickets` | a ticket as it stood at the end of a day it changed |
| `stg_plover__ticket_events` | `plover/ticket_events` | a ticket event |
| `stg_finance_close__calendar` | `calendar.csv` (close root) | a closed month and its close date |
| `stg_finance_close__net_revenue` | `net_revenue/` (close root) | an account's signed net revenue for a month |

A view is read again by every model that selects from it; the customers view, over every day's full list, is
the expensive one (docs/runbooks/cost.md).

## Calendars

### int_calendar__business_date

One row: `business_date`, the latest day Tallybird delivered invoices (conventions C4). Every "as of today" in
the warehouse is this day, never the wall clock (`dh_business_date()`).

### int_calendar__months

One row per reporting month, June 2026 to the business date's month: `next_month_utc`, and `is_closed` and
`closed_on` from finance's calendar. Revenue movements extend it with each month's measuring instant
(`int_movements__months`).

## Accounts

### int_accounts__current

One row per account in the CRM's latest export: the CRM's fields as they are today. Read by `dim_accounts`, the
crosswalk and receivables.

### int_accounts__crosswalk

One row per Tallybird customer (`customer_ref`): the account whose billing reference names it, `UNMAPPED` when
none does (conventions C1). Everything billed reaches an account through this model.

### dim_accounts

One row per account the CRM holds today: `account_name`, `segment`, `owner_email`, `country` and `region`
(`seeds/country_regions.csv`, `Other` when the country is not listed), `billing_ref`, `is_internal`,
`created_at_utc` and `churned_on`.

### dim_accounts__history

Periods per account (`account_id`, `valid_from`), half-open, of its `status`, `segment`, `owner_email` and
`billing_ref`, derived from the CRM's daily exports (ADR 0006). An account that stops appearing in the exports
is `deleted` from the first export that misses it; until then it is `active`. `dh_no_overlap` on the account.
Subsystems read an account "as it was" from here, at the instant they measure.

## Revenue

### int_revenue__lines

One row per revenue line (`line_id`): `account_id` through the crosswalk, `month` (the UTC month of its
invoice), `amount_usd` at that month's rate (conventions C3), and `first_drop_dt`, the day the line first
arrived. What counts as revenue is docs/metrics/definitions.md (`net_revenue`).

### int_revenue__credits

One row per month and account with credit notes: `amount_usd`, negative. It reads the legacy rollup's credits
under an `H1-legacy` exemption (`ducklint.toml`, DATA-311).

### int_revenue__computed_monthly

One row per month and account: `net_revenue_usd` as computed today from the lines and the credits, for every
month, closed or not.

### int_revenue__close

One row per closed month and account: `net_revenue_usd` as finance signed it. The only model that reads the close's
revenue files (ADR 0005).

### int_revenue__adjustments

One row per month and account with a difference: `prior_period_adjustment` rows booked into the first open month, equal to
what the closed months compute to today less what was signed (ADR 0005, the invariant).

### mart_finance__revenue_monthly (finance close pack)

One row per month, account and `line_source`: `signed` for closed months, `computed` for open ones, and
`prior_period_adjustment` in the first open month. Contract enforced; `dh_close_reconciles` runs on it at every
build. The metric `net_revenue` reads it.

### mart_finance__account_health (finance close pack)

One row per month and account: name and segment, net revenue (the metric), tickets opened (the metric), active
weeks (the metric `active_accounts`) and a health flag. Finance's per-account page; customer success's health
is a different model (docs/dictionary/cs.md).

## Facts

### fct_ticket_events

One row per Plover ticket event (`ticket_event_id`): the ticket, its account (`UNMAPPED` when Plover has none),
priority, `event_type`, `actor`, `assignee` and `occurred_at_utc`, with the drop metadata. Incremental (ADR 0007's
reference implementation); `meta.landing` `plover/ticket_events`, `meta.event_time` `occurred_at_utc`. Contract
enforced.

### fct_product_events

One row per product event of an organization, as declared in its grain (`meta.grain`: `event_id`,
`event_at_utc`): `org_id`, `account_id` (`dh_account_key()` of the organization), `user_id`, `event_name`,
`is_qualifying` (`seeds/siskin_event_catalog.csv`), `is_staff`, `is_monitor` and `event_at_utc`, with the drop
metadata. Anonymous visitors are not product activity. Incremental (ADR 0007); `meta.landing` `siskin/events`,
`meta.event_time` `event_at_utc`. Rows older than Siskin's landing window exist only in production's warehouse
(ADR 0007, ADR 0009). Contract enforced. Product analytics reads it through one model
(docs/dictionary/product.md).

## The metric layer

One model per registered metric (ADR 0004), each `period_start`, `account_id`, its dimensions and `value`, with
its filters applied by `dh_metric_filters()`. The definitions are docs/metrics/definitions.md; the registry is
`models/metrics/_metrics__models.yml`.

| Model | Period | Grain | Owner |
|---|---|---|---|
| `mtr_net_revenue` | month | `period_start`, `account_id` | finance |
| `mtr_active_accounts` | week | `period_start`, `account_id` (with `qualifying_events`) | product |
| `mtr_tickets_opened` | month | `period_start`, `account_id` | support |
| `mtr_first_response_hours` | month | `period_start`, `account_id`, `ticket_id` (with `priority`) | support |

A column named like a registered metric, outside the metric's inputs, is read from the metric's model (ducklint
`H4-metric`).

## The board

### mart_exec__kpi_board (board pack)

One row per month: `net_revenue_usd`, `tickets_opened` and `first_response_p50_hours` (the median of the metric).
The board pack's first page (`exports/board_pack.yml`, section `kpis`). Its net revenue is the legacy rollup's,
under the DATA-311 exemptions in `ducklint.toml`.

## Legacy

### legacy_revenue_rollup

One row per month and account: `lines_usd`, `credits_usd` and `net_revenue_usd`, as the old Airflow job computed
them (docs/runbooks/old-airflow-backfill.md), from its own source (`_legacy__sources.yml`). Being retired
(DATA-311); ADR 0001 forbids new readers.

## Seeds

| Seed | What | Owner |
|---|---|---|
| `plan_catalog` | list price per plan and currency, flat or per seat | finance |
| `fx_monthly` | USD per unit of each currency, per month | finance |
| `siskin_event_catalog` | which Siskin events count as activity | product |
| `country_regions` | the sales region of each country | sales operations |
| `plover_priority_sla` | the first-response target per priority, in hours | support operations |

Seeds load into `reference`. A seed is data with an owner: a change to its values is reviewed by them
(docs/postmortems/2026-02-fx-seed-typo.md).
