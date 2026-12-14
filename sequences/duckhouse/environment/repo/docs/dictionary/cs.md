# Data dictionary: customer health

The models of `models/marts/cs/` and the two `int_cs__*` models of `models/intermediate/`: what one row is,
what it reads and who reads it. Customer health has no ADR of its own: it reads three subsystems and follows
their rules (revenue movements, ADR 0010; receivables, ADR 0011; product, ADR 0012), and its own rules (the
components, their weights and the bands) are in the models' header comments. Column descriptions are in
`models/marts/cs/_cs_signals__models.yml`, `models/marts/cs/_cs_health__models.yml` and
`models/intermediate/_cs__models.yml`; unit tests in `models/marts/cs/_cs_health__unit_tests.yml`; singular tests
in `tests/cs/`.

Lineage, from the bottom:

```
dim_accounts__history (current period) + dim_accounts + mart_sales__territory_history -> mart_cs__accounts
accounts + movements (account months, lifetimes) + receivables (balances, payment behaviour) -> billing signals
accounts + product (account engagement, account activity weekly)                          -> product signals
accounts + support (account weekly, backlog current)                                       -> support signals
signals -> mart_cs__health_components -> mart_cs__health_scores (+ int_cs__health_components, int_cs__health_bands)
history at each month's instant + movements + receivables' aging + product + support -> mart_cs__health_monthly
health monthly -> band changes -> churn risk; health monthly + movements' churned accounts -> backtest
scores + churn risk -> owner portfolio; everything -> account 360
```

## Who is a customer here

### mart_cs__accounts (internal)

One row per customer account the CRM holds today (`account_id`): the account history's current period, status
not `deleted`, our own accounts left out. Name and region are the CRM's today (`dim_accounts`), the territory is
sales operations' (`mart_sales__territory_history`), `customer_since_utc` is the history's first period and
`tenure_days` runs to the business date. Every customer-health model is one row per account of this list, so
health, churn risk and the account view never show an account the CRM no longer holds.

## Signals

Each signal model is one row per account of `mart_cs__accounts`, internal, and reads its subsystem through that
subsystem's account-level marts only.

### mart_cs__billing_signals (internal)

MRR now and three months before (`current_mrr_usd`, `mrr_3m_ago_usd`, `mrr_change_3m_usd`) from revenue
movements' closing balances under today's accounts; the lifecycle (`first_mrr_month`, `months_paid`,
`peak_mrr_usd`, `lifecycle_state`, `churns`) from `mart_movements__account_lifetimes`; what is past due, the
oldest invoice's days past due, a credit hold and its reason, days to pay and the late-payment share of the last
six months, from `mart_receivables__customer_balances` and `mart_receivables__payment_behaviour`. An account
with no billing has empty MRR and zero balances.

### mart_cs__product_signals (internal)

`engagement_tier` (`power`, `core`, `casual`, `dormant`, or `none` without product events), `event_trend`,
active weeks of the last 4 and 12 (from the metric `active_accounts`, through
`mart_product__account_engagement`), users of the last 28 days, the breadth of core features used, the primary
feature, the last event day and days since, and the last twelve reporting weeks' activity
(`mart_product__account_activity_weekly`): weeks with events, peak weekly users, events in the last four weeks
against the four before, and sessions. Activity counts for the account product analytics counts it for.

### mart_cs__support_signals (internal)

Over the last 13 weeks (`mart_support__account_weekly`): tickets opened, urgent or high ones, service targets
missed; at the end of the business date (`mart_support__backlog_current`): open tickets, the oldest one's age,
whether one has passed its escalation point; and the median hours to solve the tickets of the last 13 weeks.
Tickets count for the account Plover's ticket names (conventions C1).

## Health

### int_cs__health_components

One row per component (`component`): `product` (0.40), `billing` (0.25), `payments` (0.20), `support` (0.15),
with `component_order` and a `description`. The weights add up to one; customer success sets them.

### int_cs__health_bands

One row per band (`health_band`): `at_risk` [0, 40), `watch` [40, 70), `healthy` [70, 100], half-open, with
`band_order`. An at-risk account gets a call from its owner within the week; watch accounts are reviewed in the
monthly book review.

### mart_cs__health_components (internal)

One row per account: each component scored 0 to 100 from its signals. The scoring is in the model's header:
product from the engagement tier and the trend; billing from MRR's direction over three months (50 for an
account that never paid, 0 for one that paid and stopped); payments from what is past due and credit holds;
support from missed targets, urgent tickets and escalations.

### mart_cs__health_scores (customer health)

One row per account customer success looks after, at the business date (`scored_on`): `health_score` (the
components weighted by `int_cs__health_components`), `health_band`, `primary_driver` (the component pulling the
score down most), the four component scores, and the signals an owner opens a call with (tier, trend, MRR,
past due, open tickets, missed targets). `tests/cs/assert_health_score_is_the_weighted_components.sql` checks
the score; `assert_health_scores_every_account_once.sql` that every account of `mart_cs__accounts` has exactly
one row here, in churn risk and in the account view.

### mart_cs__health_monthly (customer health trends)

One row per month and customer account the CRM held at the month's instant (status not `deleted`, read from
`mart_movements__account_status_months`; ours left out): the four components scored from what the month shows
(the share of the month's weeks the metric counted the account active; opening and closing MRR; past due at the
month's instant from `mart_receivables__ar_aging`; missed targets and urgent tickets in the month's weeks), the
score, the band and `band_order`. No credit holds: they are known only at the business date.

### mart_cs__health_band_changes (customer health trends)

One row per month and account whose band changed from the month before: `from_band`, `to_band`, `direction`
(`improved` or `worsened`), `score_change` and `main_component` (the component that moved most). An account's
first month has no change. Read by churn risk.

## Churn risk

### mart_cs__churn_risk (customer health)

One row per account at the business date: seven warning signs as flags, their points, `risk_points`,
`risk_level` (`high` at 6 or more, `medium` at 3, `low` below), `risk_reasons` (the signs shown, in order) and
`mrr_at_risk_usd` (current MRR, for paying accounts only).

| Sign | Points | When |
|---|---|---|
| `usage_falling` | 3 | product events falling, or the account dormant |
| `usage_gone_quiet` | 2 | a paying account with no product event in 21 days |
| `mrr_falling` | 3 | less MRR than three months before |
| `payment_trouble` | 2 | on credit hold, or an invoice more than 30 days past due |
| `health_worsened` | 2 | its band worsened in the latest month |
| `support_strain` | 1 | 3 or more targets missed in 13 weeks, or a ticket past escalation |
| `owner_changed` | 1 | the account changed owner in the last 90 days (`mart_sales__owner_changes`) |

### mart_cs__churn_risk_backtest (customer health trends)

One row per month and band: the paying accounts in the band that month, how many churned in the following three
months (`mart_movements__churned_accounts`), split by why (`churned_account_closed`: the CRM closed the account;
`churned_subscription_ended`), and `churn_rate_3m`. `months_observed` says how many of the three months are
reported yet; a recent month's rate is to date. When `at_risk` stops churning more than `healthy`, customer
success re-weighs the components. `tests/cs/assert_backtest_counts_every_paying_month.sql` checks that every
paying account-month of health monthly is counted once.

## Views for people

### mart_cs__account_360 (account view)

One wide row per account customer success looks after: who it is (name, status, segment, region, territory,
owner and since when, customer since and tenure), what it pays (MRR, ARR, the three months' change, lifecycle,
first month, months paid), what it owes (past due, oldest days past due, credit hold, late-payment share, last
payment), how it uses the product (tier, trend, users of 28 days, active weeks of 12, primary feature, last event
day), support (open tickets, opened and missed in 13 weeks, last ticket), health and churn risk.

### mart_cs__owner_portfolio (customer health)

One row per owner (`owner_email`; `unowned` for accounts without one): the accounts they own today, how many are
healthy, on watch and at risk, the MRR in each band, the average score, and the accounts at high churn risk with
their MRR. The monthly book review starts here.

## Dashboards

| Exposure | Owner | Reads |
|---|---|---|
| `customer_health` | Customer success | health scores, churn risk, owner portfolio |
| `customer_health_trends` | Customer success | health monthly, band changes, churn-risk backtest |
| `account_view` | Customer success | account 360 |

The exposures are in `models/marts/cs/_cs_health__exposures.yml`. No file is exported from customer health
today; a health file for the CRM would follow ADR 0013 and read `mart_exports__living_accounts`.
