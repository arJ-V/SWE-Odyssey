# Data dictionary: revenue movements

The models of `models/marts/movements/` and the four `int_movements__*` models of `models/intermediate/`,
what each row is, and who reads it. The rules are ADR 0010; the column descriptions are in
`models/marts/movements/_movements__models.yml` and `models/intermediate/_movements__models.yml`. Money is
USD at the month's rate (conventions C3); months are the first day of the UTC month (conventions C2).

Lineage, from the bottom:

```
int_revenue__lines + stg_tallybird__invoice_lines -> int_movements__billed_subscriptions
int_calendar__months + int_calendar__business_date -> int_movements__months
fx_monthly -> int_movements__fx_changes
billed subscriptions -> int_movements__account_currencies
                                                       |
billed subscriptions, months, dim_accounts -> mart_movements__mrr_basis   (the only reader of MRR)
dim_accounts__history, months -> mart_movements__account_status_months    (the history at a month's end)
                                                       |
basis -> account_months, account_plan_months -> mrr_movements, mrr_movements_by_plan -> the bridges,
retention, cohorts, breakdowns and the growth page
status months + billed subscriptions -> logo_months -> logo_movements -> logo bridges and cohorts
```

To list a model's readers: `rg "ref\('mart_movements__account_months'\)" models tests`, or the manifest
after a build (`.dh/target/manifest.json`, `child_map`).

## Intermediate

### int_movements__months

One row per reporting month (`month`). `previous_month`, `month_index` (1 for the first), `is_first_month`,
`measured_at_utc` (the month's last instant; for the month in progress, the end of the business date),
`is_closed` and `closed_on` from finance's calendar. Read by nearly every movement model; it is where "the
month's end" is decided once.

### int_movements__fx_changes

One row per month and currency: `usd_per_unit` and the month before's `previous_usd_per_unit`, from
`seeds/fx_monthly.csv`. Read by the movement models for the currency effect.

### int_movements__account_currencies

One row per account billed for a subscription: `currency` when all its subscription lines bill in one
currency, else NULL (no currency effect); `billing_customers`. Read by the movement models.

### int_movements__billed_subscriptions

One row per month, Tallybird customer and plan: `subscription_lines` and `billed_usd`, the revenue lines
of kind `subscription` by the UTC month of their invoice, with the invoices' `currency` and `account_id`
from the crosswalk. Read by the
basis (while it reads invoices), by the logos (billing evidence per customer) and by
`mart_movements__unattributed_billing`.

## The basis and the history

### mart_movements__mrr_basis (internal)

One row per month, account and plan: `mrr_usd`. The only movement model that reads MRR (ADR 0010).
Accounts are today's (`UNMAPPED` for MRR no account owns); our own accounts are left out.

### mart_movements__account_status_months (internal)

One row per CRM account and month from its first appearance: `status`, `segment`, `owner_email`,
`billing_ref` and `status_since_utc`, from the history period in effect at `measured_at_utc`. Read by the
logos, the churn reasons and the segment and owner breakdowns.

### mart_movements__account_months (internal)

One row per account and month from its first month with MRR to the last reporting month:
`opening_mrr_usd`, `closing_mrr_usd`, `first_mrr_month`, `had_mrr_before`, `month_index`,
`is_first_month`. The balances every account movement is classified from.

### mart_movements__account_plan_months (internal)

One row per account, plan and month where the plan's opening or closing MRR is not zero. The balances of
the plan view.

## Movements

### mart_movements__mrr_movements

One row per month, account and `movement_type` (`opening_balance`, `new`, `reactivation`, `expansion`,
`contraction`, `churn`, `fx`, `unattributed`) with `mrr_change_usd`; types with no change have no row.
Contracted. Exposure `customer_cohorts`.

### mart_movements__mrr_movements_by_plan (internal)

One row per month, account, plan and movement type, with `plan_change_in` and `plan_change_out` for plans
taken up or given up. Read by the plan bridge and the plan transitions.

### mart_movements__mrr_bridge

One row per month: `opening_mrr_usd`, `opening_balance_usd`, `new_mrr_usd`, `reactivation_mrr_usd`,
`expansion_mrr_usd`, `contraction_mrr_usd`, `churned_mrr_usd`, `fx_mrr_usd`, `unattributed_mrr_usd`,
`net_new_mrr_usd` and `closing_mrr_usd`. Contracted; `tests/movements/assert_mrr_bridge_balances.sql`
checks it balances and closes at the basis's total. Exposure `revenue_growth`.

### mart_movements__plan_bridge

One row per month and plan: opening and closing MRR, `gained_mrr_usd`, `plan_change_in_usd`,
`plan_change_out_usd`, `seat_and_price_usd`, `churned_mrr_usd`, `other_mrr_usd`. Exposure `revenue_growth`.

### mart_movements__plan_transitions

One row per month and pair of plans (`from_plan_code`, `to_plan_code`): `accounts`, `from_mrr_usd`,
`to_mrr_usd`, `mrr_change_usd`. Exposure `revenue_growth`.

### mart_movements__closed_month_movements

One row per closed month and movement type, with `closed_on`, `accounts` and `mrr_change_usd`. The close
pack's growth page. Exposure `revenue_growth`.

### mart_movements__trailing_movements

One row per month: each movement type over the month and the two before it (`window_start`,
`months_in_window`), against `window_opening_mrr_usd`, with the window's `quick_ratio`. Exposure
`revenue_growth`.

### mart_movements__top_movers

The ten largest rises and the ten largest falls per month (`direction`, `mover_rank`), currency effect
left out, with the account's name and segment today. Exposure `revenue_growth`.

## ARR

### mart_movements__arr_accounts

One row per month and paying account: `arr_usd` (twelve times closing MRR) and `arr_band`. Exposure
`board_arr`.

### mart_movements__arr_bridge_quarterly

One row per calendar quarter: opening and closing ARR and each movement type annualized, with
`months_reported`. Contracted. Exposure `board_arr`.

## Retention and cohorts

### mart_movements__net_retention

One row per month and `window_months` (1, 3, 12): `cohort_accounts`, `retained_accounts`,
`starting_mrr_usd`, `ending_mrr_usd`, `retained_mrr_usd`, `net_revenue_retention`,
`gross_revenue_retention`. Contracted. Exposure `revenue_growth`; the growth page reads the 3-month window.

### mart_movements__segment_retention

One row per month, window and segment (the segment at the window's start). Exposure `sales_book`.

### mart_movements__logo_cohorts

One row per cohort month and month: `months_since_start`, `cohort_logos`, `retained_logos`,
`logo_retention`. Exposure `customer_cohorts`.

### mart_movements__revenue_cohorts

One row per cohort month and month: `starting_mrr_usd`, `cohort_closing_mrr_usd`, `revenue_retention`.
Exposure `customer_cohorts`.

### mart_movements__account_lifetimes

One row per account that ever had MRR: first and last month with MRR, `months_paid`, `peak_mrr_usd`,
`current_mrr_usd`, `lifetime_mrr_usd`, `churns`, `reactivations` and `lifecycle_state` (`paying`,
`reactivated`, `churned`, `unattributed`). Exposure `customer_cohorts`.

## Logos

### mart_movements__logo_months (internal)

One row per CRM account (ours left out) and month from its first appearance: `status`, `segment`,
`owner_email`, `billing_ref`, `is_billed` and `is_customer` (active and billed for a subscription).

### mart_movements__logo_movements

One row per account and month in which it became or stopped being a logo: `logo_movement`
(`opening_balance`, `new`, `returned`, `lost`) and, for a lost logo, `lost_reason` (`account_closed`,
`billing_stopped`). Exposure `customer_cohorts`.

### mart_movements__logo_bridge

One row per month: `opening_logos`, `opening_balance_logos`, `new_logos`, `returned_logos`,
`churned_logos` (of which `closed_account_logos`), `closing_logos` and `logo_churn_rate`. Contracted;
`tests/movements/assert_logo_bridge_balances.sql`. Exposure `board_arr`; the growth page reads it.

### mart_movements__logo_bridge_by_segment

One row per month and segment, with `segment_moves_logos` for paying accounts that changed segment; each
segment balances and the segments add up to the company
(`tests/movements/assert_segment_logo_bridges_balance.sql`). Exposure `sales_book`.

## Breakdowns

### mart_movements__mrr_by_segment, mart_movements__mrr_by_region

One row per month, segment (or region) and movement type: `accounts` and `mrr_change_usd`. Segment is
the history's at the month's end; region is today's (`dim_accounts`). Exposure `sales_book`.

### mart_movements__mrr_by_owner

One row per month and owner at the month's end: the owner's book (`paying_accounts`, opening and closing
MRR) and its `won_mrr_usd`, expansion, contraction and churn. Exposure `sales_book`.

### mart_movements__churned_accounts

One row per account and month of churn: `lost_mrr_usd`, `last_plan_code`, `months_paid`, `segment`,
`owner_email` and `churn_reason` (`account_closed`, `subscription_ended`). Contracted. Exposure
`revenue_growth`.

### mart_movements__plan_mix

One row per month and plan: `paying_accounts`, `plan_mrr_usd`, `share_of_mrr`, `average_account_mrr_usd`.
Exposure `revenue_growth`.

### mart_movements__unattributed_billing

One row per month and Tallybird customer whose subscription billing no account owns: its `currency`,
`subscription_lines`, `billed_usd` and `months_unattributed`. Exposure
`revenue_growth`; finance works it down with sales operations.

### mart_movements__growth_kpis

One row per month: `closing_mrr_usd`, `closing_arr_usd`, `net_new_mrr_usd`, `quick_ratio`,
`paying_accounts`, `average_account_mrr_usd`, `paying_logos`, `logo_churn_rate`, `revenue_churn_rate`,
`net_revenue_retention_3m`, `gross_revenue_retention_3m`. Contracted. Exposure `revenue_growth`.

## Tests

- Grain: every model carries `dh_grain` on its declared grain (ADR 0003).
- Bridges: `tests/movements/` (the MRR bridge, each account's movements in both views, the logo bridge,
  the segments' logo bridges).
- Rules: `models/marts/movements/_movements__unit_tests.yml`, one unit test per rule of ADR 0010.
